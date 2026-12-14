#include "q4t/server/auxiliary_resources.h"
#include "../../tests/server_file_pdf_test.cpp"

Q4T_TEST(pdf_no_worker_headroom_is_retryable_service_capacity) {
  using q4t::server::OptionalMemoryBudget;
  static uint64_t available = 0;
  auto owner = OptionalMemoryBudget::Service(
      [](uint64_t required) { return required <= available; });
  const auto input = Pdf();
  const auto control = Control();
  FileDocument document;
  const auto denied =
      ParsePdfFileDocument(input, {}, {}, "low", Access(), &document, control);
  Q4T_CHECK(denied.http_status == 503 &&
            denied.code == "file_document_worker_capacity");
  Q4T_CHECK(Clean(control, 0) && !owner->Used() && document.pages.empty());
  available = control.address_space_bytes + OptionalMemoryBudget::kMargin;
  const auto retry =
      ParsePdfFileDocument(input, {}, {}, "low", Access(), &document, control);
  Q4T_CHECK(retry.ok() && document.pages.size() == 2 &&
            document.text.find("Q4T actual PDF page 1") != std::string::npos &&
            document.text.find("Q4T actual PDF page 2") != std::string::npos &&
            document.source_sha256 == Digest(input.bytes));
  Q4T_CHECK(!owner->Used() && control.counters->started > 0 &&
            Clean(control, control.counters->started.load()));
  return true;
}
