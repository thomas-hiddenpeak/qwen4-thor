# A managed three-program upgrade must use the gateway from this build.
file(SHA256 "${INGRESS}" digest)
file(WRITE "${OUTPUT}.tmp"
  "#pragma once\nnamespace q4t::service::native {\n"
  "inline constexpr char kIngressSha256[] = \"${digest}\";\n}\n")
file(RENAME "${OUTPUT}.tmp" "${OUTPUT}")
