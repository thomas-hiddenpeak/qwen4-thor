#include "chat_model_step.h"

#include "object_protocol.h"
#include "q4t/server/lifetime.h"
#include "q4t/server/request_admission.h"

namespace q4t::server {
ObjectReply VerifyBackgroundHistory(
    std::atomic<int>& active, int limit, RequestControl& control,
    const std::function<bool()>& cancelled,
    const std::function<ObjectReply()>& verify) {
  using object_detail::Error;
  const auto interrupted = [&] {
    if (std::string_view(control.Reason()) == "deadline_exceeded")
      return Error(408, "request_deadline_exceeded",
                   "Sheet verification expired");
    return Error(499, "request_cancelled", "Sheet verification cancelled");
  };
  if (control.Cancelled() || (cancelled && cancelled())) return interrupted();
  RequestAdmissionLease lease(active, limit);
  if (!lease.TryAcquire())
    return Error(503, "capacity_exhausted", "Text request capacity exhausted");
  auto reply = verify();
  if (reply.commit_unknown || (!reply.ok() && control.Failed())) return reply;
  if (control.Failed())
    return Error(503, "file_preparation_incomplete",
                 "Sheet verification failed");
  if (control.Cancelled() || (cancelled && cancelled())) return interrupted();
  if (reply.ok() && !control.Finish()) return interrupted();
  return reply;
}

ObjectReply ExecuteInternalModelStep(
    int fd, InternalModelStep* step,
    const std::shared_ptr<RequestControl> control,
    const InternalModelExecutor& execute) {
  if (!step || !control || !step->before_model || !execute)
    return object_detail::Error(500, "file_preparation_state_invalid",
                                "Invalid native model step ownership");
  auto* parent = detail::HttpResponseContext::Current(fd);
  if (!parent || !parent->Client().Allowed())
    return object_detail::Error(503, "object_scope_unavailable",
                                "Authenticated model owner unavailable");
  const auto progress = control->Progress();
  ScopeExit release([&] {
    control->BindProgress(progress);
    step->accounting.CloseStep();
  });
  detail::HttpResponseContext context(
      detail::HttpResponseContext::Detached{fd});
  ScopeExit usage([&] {
    context.RefreshUsage();
    parent->Usage().Merge(context.Usage().Total());
    parent->RefreshUsage();
  });
  context.SetClient(parent->Client(), nullptr, parent->RateDomain());
  context.SetTraceId(parent->TraceId());
  context.SetErrorObserver(
      [](void* owner, int status, std::string_view message,
         std::string_view code) noexcept {
        try {
          auto* work = static_cast<InternalModelStep*>(owner);
          if (work->error.ok())
            work->error = object_detail::Error(status, std::string(code),
                                               std::string(message));
        } catch (...) {
          // The generic incomplete-step result below still fails closed.
        }
      },
      step);
  // Keep our strong reference until the exit guard has restored progress.
  execute(context.State(), control);
  if (!step->error.ok()) return step->error;
  if (!step->completed)
    return object_detail::Error(503, "file_preparation_incomplete",
                                "Native model preparation did not complete");
  return {};
}
}  // namespace q4t::server
