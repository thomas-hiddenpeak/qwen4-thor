#pragma once

#include "agent_environment_bindings.h"
#include "agent_workspace_copy.h"
#include "q4t/server/agent_environment.h"
#include "q4t/server/file_input.h"

namespace q4t::server {
struct FileInputBudget;
}  // namespace q4t::server

namespace q4t::server::environment_detail {
// Called before publishing a hosted workspace. Only the caller-owned template
// is opened. Secret configuration stays in the private definition.
ObjectReply PrepareAttachment(ObjectStore& objects, const StateAccess& access,
                              const io::Json& input,
                              const std::string& session_id,
                              const io::Json& vaults, ObjectRequest* write,
                              std::shared_ptr<WorkspaceCopies>* copies,
                              bool allow_pending = false);
// Resolve shared files from the single workspace record for current views.
ObjectReply PrepareWorkspaceActivity(ObjectStore& objects,
                                     const StateAccess& access,
                                     const io::Json& stored,
                                     ObjectRequest* change,
                                     const std::string& session = {},
                                     const std::string& turn = {});
ObjectReply RefreshWorkspaceFiles(ObjectStore& objects,
                                  const StateAccess& access,
                                  const io::Json& record, io::Json* session);
ObjectReply ResolveDefinition(ObjectStore& objects, const StateAccess& access,
                              const io::Json& environment,
                              io::Json* definition);
ObjectReply PublicTemplate(const io::Json& config, const std::string& id,
                           int64_t created, int64_t updated);
ObjectReply ReadHostedInlineSkill(const io::Json& skill,
                                  const BinaryAccess& owner,
                                  FileInputBudget* budget,
                                  const std::string& field,
                                  SkillPackage* package);
ObjectReply InstallSkills(ObjectStore& objects, const StateAccess& access,
                          const io::Json& skills, WorkspaceCopies& copies,
                          io::Json* installed);
ObjectReply ReadHostedSkill(ObjectStore& objects, const StateAccess& access,
                            const std::string& workspace, size_t index,
                            SkillPackage* package);
bool ValidWorkspaceFile(std::string_view path);
ObjectReply WorkspaceFiles(ObjectStore& objects, const StateAccess& access,
                           std::string_view method, std::string_view target,
                           const io::Json& input, const io::Json& stored,
                           const io::Json& resource);
ObjectReply SnapshotFile(const io::Json& source, WorkspaceCopies& copies,
                         std::string param, io::Json* installed,
                         io::Json* content);
ObjectReply CheckWorkspaceSettings(const io::Json& definition,
                                   const io::Json& settings);
io::Json EnvironmentResource(const std::string& id, const char* status);
ObjectReply InstallWorkspace(const std::string& id, io::Json* definition,
                             WorkspaceCopies& copies, const io::Json& skills);
ObjectReply SealDefinition(ObjectStore& objects, const StateAccess& access,
                           const std::string& id, const io::Json& definition,
                           io::Json* sealed);
ObjectReply OpenDefinition(ObjectStore& objects, const StateAccess& access,
                           const std::string& id, const io::Json& sealed,
                           io::Json* definition);
}  // namespace q4t::server::environment_detail
