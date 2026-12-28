# The privileged entry program may run only its matching native engine.
file(SHA256 "${ENGINE}" digest)
file(WRITE "${OUTPUT}.tmp"
  "#pragma once\nnamespace q4t::service::native {\n"
  "inline constexpr char kEntryEngineSha256[] = \"${digest}\";\n}\n")
file(RENAME "${OUTPUT}.tmp" "${OUTPUT}")
