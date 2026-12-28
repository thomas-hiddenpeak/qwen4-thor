#include "vector_stores_internal.h"

#include <algorithm>

#include "q4t/server/input_contract.h"

namespace q4t::server::vector_store_detail {
ObjectReply PageBudget::Admit() {
  const auto bytes = cost_.GuardedBytes();
  if (bytes && !memory_->GrowGuardedTo(bytes))
    return Error(503, "vector_page_memory_exhausted",
                 "Insufficient memory to list vector store resources");
  return {};
}

ObjectReply PageBudget::RetainParent(const Json& parent) {
  if (!memory_) return {};
  // This snapshot stays live across IPC, but never goes on the wire.
  cost_.tree += responses_detail::MeasureInputJson(parent).capacity;
  return Admit();
}

ObjectReply PageBudget::Add(const Json& item) {
  if (!memory_) return {};
  cost_.Add(item);
  ++cost_.wire;
  return Admit();
}

ObjectReply SelectFilePage(std::span<const Json> rows, const Json& page,
                           std::vector<const Json*>* selected, bool* more) {
  selected->clear();
  *more = false;
  std::string param;
  auto valid = InputFields(
      page, {"after", "before", "limit", "order", "filter"}, &param, "query");
  if (!valid) return Invalid(valid.message(), param);
  const auto limit = page.GetInt("limit", 20);
  const auto after = page.GetString("after"), before = page.GetString("before");
  const auto order = page.GetString("order", "desc");
  const auto filter = page.GetString("filter");
  for (const auto* key : {"after", "before", "order", "filter"})
    if (page.Has(key) && !page.Find(key)->IsString())
      return Invalid("Expected a string", key);
  if ((page.Has("limit") && !IsInputInteger(*page.Find("limit"))) ||
      limit < 1 || limit > 100 || (page.Has("after") && !ValidId(after)) ||
      (page.Has("before") && !ValidId(before)) ||
      (!after.empty() && !before.empty()) ||
      (order != "asc" && order != "desc") ||
      (page.Has("filter") && filter != "in_progress" && filter != "completed" &&
       filter != "failed" && filter != "cancelled"))
    return Invalid("Invalid file pagination", "query");
  const bool backward = !before.empty();
  const bool descending = (order == "desc") != backward;
  const auto key = [](const Json* row) {
    return std::pair(row->GetInt("created_at"),
                     std::string_view(row->Find("file_id")->str));
  };
  const auto less = [&](const Json* a, const Json* b) {
    return descending ? key(a) > key(b) : key(a) < key(b);
  };
  // A detached or filtered-out row can still be a valid cursor.
  const Json* anchor = nullptr;
  if (!after.empty() || backward) {
    const auto& cursor = backward ? before : after;
    const auto found = std::ranges::find_if(rows, [&](const Json& row) {
      return row.Find("file_id")->str == cursor;
    });
    if (found == rows.end())
      return Invalid("Cursor is not in this list", "query");
    anchor = &*found;
  }
  // Keep only the nearest limit pointers, with the farthest one on top.
  selected->reserve(limit);
  for (const auto& row : rows) {
    if (row.GetBool("detached") ||
        (!filter.empty() && row.GetString("status") != filter) ||
        (anchor && !less(anchor, &row)))
      continue;
    if (selected->size() == static_cast<size_t>(limit)) {
      *more = true;
      if (!less(&row, selected->front())) continue;
      std::pop_heap(selected->begin(), selected->end(), less);
      selected->back() = &row;
    } else {
      selected->push_back(&row);
    }
    std::push_heap(selected->begin(), selected->end(), less);
  }
  std::sort_heap(selected->begin(), selected->end(), less);
  if (backward) std::ranges::reverse(*selected);
  return {};
}
ObjectReply FilePage(Json items, bool more) {
  auto first =
      items.array.empty() ? String("") : *items.array.front().Find("id");
  auto last = items.array.empty() ? String("") : *items.array.back().Find("id");
  return Result(Object({{"object", String("list")},
                        {"data", std::move(items)},
                        {"first_id", std::move(first)},
                        {"last_id", std::move(last)},
                        {"has_more", Boolean(more)}}));
}
}  // namespace q4t::server::vector_store_detail
