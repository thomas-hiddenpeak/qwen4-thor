#include "web_provider.h"

#include <algorithm>
#include <limits>
#include <map>
#include <set>

#include "file_fetch_internal.h"
#include "object_protocol.h"
#include "q4t/server/input_contract.h"

namespace q4t::server {
namespace {
using namespace object_detail;
constexpr uint64_t kResponseBytes = 512U << 10;

std::string QueryUrl(const WebSearchProvider& provider, std::string_view query,
                     size_t limit) {
  static constexpr char hex[] = "0123456789ABCDEF";
  auto url = provider.endpoint;
  if (provider.kind == WebSearchProvider::Kind::kMediaWikiOpenSearch)
    url += "?action=opensearch&format=json&limit=" + std::to_string(limit) +
           "&search=";
  else if (provider.kind == WebSearchProvider::Kind::kMediaWikiSearch)
    url +=
        "?action=query&format=json&formatversion=2&generator=search"
        "&prop=info&inprop=url&gsrlimit=" +
        std::to_string(limit) + "&gsrsearch=";
  else
    url += "?q=";
  for (unsigned char c : query) {
    if ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
        (c >= '0' && c <= '9') || c == '-' || c == '.' || c == '_' ||
        c == '~') {
      url += static_cast<char>(c);
    } else {
      url += '%';
      url += hex[c >> 4];
      url += hex[c & 15];
    }
  }
  return url;
}

// The Action API returns the query and parallel title, description and URL
// columns. Only a subsequent, separately authorized page fetch supplies text.
const Json* OpenSearchUrls(const Json& data, const std::string& query) {
  if (!data.IsArray() || data.array.size() != 4 || !data.array[0].IsString() ||
      data.array[0].str != query)
    return nullptr;
  const auto& urls = data.array[3];
  if (!urls.IsArray()) return nullptr;
  for (size_t i = 1; i < data.array.size(); ++i) {
    const auto& column = data.array[i];
    if (!column.IsArray() || column.array.size() != urls.array.size() ||
        !std::ranges::all_of(column.array, &Json::IsString))
      return nullptr;
  }
  return &urls;
}

bool FullTextUrls(const Json& data, size_t limit, Json* urls) {
  // prop=info completes in one batch. A continuation can still indicate
  // additional search hits beyond the requested window.
  if (!data.GetBool("batchcomplete") || data.Has("error") ||
      data.Has("errors") || data.Has("warnings"))
    return false;
  *urls = Array();
  const auto* query = data.Find("query");
  if (!query) return !data.Has("continue");
  const auto* pages = query->GetArray("pages");
  if (!pages || pages->array.size() > limit ||
      (pages->array.empty() && data.Has("continue")))
    return false;
  // Generator pages arrive in page order. 'index' is the search rank.
  std::map<int, const Json*> ranked;
  for (const auto& page : pages->array) {
    const auto* rank = page.Find("index");
    const auto* url = page.Find("fullurl");
    if (!rank || !IsInputInteger(*rank) || rank->number < 1 ||
        rank->number > std::numeric_limits<int>::max() || !url ||
        !url->IsString() || url->str.empty() ||
        !ranked.emplace(static_cast<int>(rank->number), url).second)
      return false;
  }
  for (const auto& entry : ranked) urls->array.push_back(*entry.second);
  return true;
}

ObjectReply Discover(const WebDeploymentPolicy& policy,
                     const WebSearchOptions& options, const std::string& query,
                     const BinaryAccess& access, FileInputBudget* budget,
                     std::vector<std::string>* urls, GrammarControl control) {
  const auto& provider = *policy.provider;
  const std::string url = QueryUrl(provider, query, policy.max_pages);
  FileInputSource source;
  source.kind = FileInputSource::Kind::kUrl;
  source.value = url;
  source.param = "web_search.query";
  if (source.value.size() > 8192)
    return Error(413, "web_search_provider_query_capacity",
                 "Encoded search query exceeds the provider URL capacity");
  if (budget->used_files >= budget->max_files ||
      budget->used_bytes >= budget->max_bytes)
    return Error(413, "web_search_capacity", "Web execution budget exhausted");
  FileInputBudget transfer;
  transfer.max_files = 1;
  transfer.max_bytes =
      std::min(kResponseBytes, budget->max_bytes - budget->used_bytes);
  FileFetchReceipt receipt;
  auto reply = FetchFileInput(access, source, provider.fetch, &transfer,
                              &receipt, control);
  budget->used_files += transfer.used_files;
  budget->used_bytes += transfer.used_bytes;
  if (!reply.ok()) {
    if (reply.code == "file_fetch_http_error" ||
        reply.code == "file_fetch_dns_failed" ||
        reply.code == "file_fetch_transport_failed" ||
        reply.code == "file_fetch_tls_failed")
      return Error(503, "web_search_provider_unavailable",
                   "Search provider did not serve the query");
    return reply;
  }
  Json data;
  if (receipt.content.mime_type != "application/json" ||
      !io::ParseJson(receipt.content.bytes, &data, false,
                     {.max_depth = 16,
                      .max_values = 32768,
                      .max_string_bytes = kResponseBytes,
                      .reject_duplicate_keys = true}))
    return Error(502, "web_search_provider_invalid",
                 "Invalid search provider response");
  if (provider.kind != WebSearchProvider::Kind::kMwmblV2) {
    // The Action API reports replica lag in an otherwise successful HTTP 200.
    const auto* error = data.Find("error");
    if (error && error->GetString("code") == "maxlag")
      return Error(503, "web_search_provider_unavailable",
                   "Search provider is temporarily unavailable");
  }
  Json ranked;
  const Json* results = nullptr;
  switch (provider.kind) {
    case WebSearchProvider::Kind::kMwmblV2:
      if (data.GetString("query") == query) results = data.GetArray("results");
      break;
    case WebSearchProvider::Kind::kMediaWikiOpenSearch:
      results = OpenSearchUrls(data, query);
      break;
    case WebSearchProvider::Kind::kMediaWikiSearch:
      if (FullTextUrls(data, policy.max_pages, &ranked)) results = &ranked;
      break;
  }
  if (!results)
    return Error(502, "web_search_provider_invalid",
                 "Invalid search provider response");
  std::set<std::string> unique;
  for (const auto& item : results->array) {
    const auto raw = provider.kind == WebSearchProvider::Kind::kMwmblV2
                         ? item.GetString("url")
                         : item.str;
    if (raw.empty())
      return Error(502, "web_search_provider_invalid",
                   "Missing search result URL");
    file_detail::Url parsed;
    if (file_detail::ParseUrl(raw, &parsed) &&
        file_detail::AllowedUrl(parsed, policy.fetch) &&
        WebSearchUrlAllowed(raw, options) &&
        unique.insert(parsed.Text()).second)
      urls->push_back(parsed.Text());
    if (urls->size() >= policy.max_pages) break;
  }
  return {};
}
}  // namespace

ObjectReply DiscoverWebUrls(const WebDeploymentPolicy& policy,
                            const WebSearchOptions& options,
                            std::span<const std::string> queries,
                            const BinaryAccess& access, FileInputBudget* budget,
                            std::vector<std::string>* urls,
                            GrammarControl control) {
  std::vector<std::vector<std::string>> lists;
  for (const auto& query : queries) {
    auto reply = Discover(policy, options, query, access, budget,
                          &lists.emplace_back(), control);
    if (!reply.ok()) return reply;
  }
  // Interleave queries before applying the shared page limit.
  std::set<std::string> seen;
  for (size_t rank = 0; rank < policy.max_pages; ++rank)
    for (const auto& list : lists) {
      if (rank < list.size() && seen.insert(list[rank]).second)
        urls->push_back(list[rank]);
      if (urls->size() == policy.max_pages) return {};
    }
  return {};
}
}  // namespace q4t::server
