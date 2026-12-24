// Private to the two resource programs. No API accepts a PID, changes host-wide
// controllers, authorizes GPU work or signals a process.
#pragma once

#include "native_resource.h"

namespace q4t::service::native::resources::admin {
Json Dispatch(int argc, char** argv);
// Entry touches only the calling process, never a supplied PID.
Json EnterOuter(const std::string& directory, const std::string& service,
                const std::string& expected);
void JoinOuter(const Json& record);
void JoinService(const Json& record);

OwnedFd Secure(const std::string& absolute);
bool Exists(int parent, const std::string& name);
struct stat Stat(int fd);
Json Identity(const struct stat& info);
void ExactContents(int fd, std::initializer_list<std::string_view> allowed,
                   bool directories_only = false);
// A shape for checking the canonical bound before touching the kernel.
Json LargestRecord(const Json& authority);
Json Create(const Json& authority);
bool Present(const Json& authority);
void RemoveEmpty(const Json& authority);
}  // namespace q4t::service::native::resources::admin
