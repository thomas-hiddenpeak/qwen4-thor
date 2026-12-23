// Optional operator-owned, read-only TLS resource for hosted shell containers.
#pragma once

#include "q4t/server/file_fetch.h"

namespace q4t::server {
inline constexpr size_t kShellResourceBytes = 64 << 10;
inline constexpr unsigned kShellResourceReads = 4;
io::Json ShellResourceDescription();

struct ShellNetworkPolicy {
  std::string endpoint;
  std::string host;
  std::vector<std::string> scopes;
  FileFetchOptions network;
};

Status ParseShellNetworkPolicy(std::string_view raw,
                               ShellNetworkPolicy* output);
Status LoadShellNetworkPolicy(const std::string& path,
                              ShellNetworkPolicy* output);
int RunShellNetworkPolicyCheck(int argc, char** argv);

// Check the whole tenant allowlist. Each permitted destination also needs an
// independently authorized tenant scope at execution time.
ObjectReply CheckShellNetworkPolicy(const io::Json& network,
                                    const ShellNetworkPolicy* deployment);
ObjectReply ValidateShellResourceCredentials(
    const io::Json& secrets, const ShellNetworkPolicy& deployment);
ObjectReply AuthorizeShellResource(const ShellNetworkPolicy& deployment,
                                   std::string_view scope,
                                   std::string_view url);

// The trusted HTTP reader performs one GET of the configured resource.
// The isolated shell interpreter never receives this bearer or a socket.
ObjectReply ReadShellResource(const ShellNetworkPolicy& policy,
                              const BinaryAccess& access, std::string_view url,
                              std::string_view bearer);
int MaybeRunShellResourceWorker(int argc, char** argv);
}  // namespace q4t::server
