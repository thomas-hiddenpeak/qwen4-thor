# Generate only after linking the native Guardian. The engine CLI records
# this identity independently of the files found beside it at install time.
file(SHA256 "${GUARDIAN}" digest)
file(WRITE "${OUTPUT}.tmp"
  "#pragma once\nnamespace q4t::service::native {\n"
  "inline constexpr char kGuardianSha256[] = \"${digest}\";\n}\n")
file(RENAME "${OUTPUT}.tmp" "${OUTPUT}")
