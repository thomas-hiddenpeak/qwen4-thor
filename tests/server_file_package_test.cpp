#include "../src/server/file_package.h"
#include "../src/server/file_zip.h"
#include "../src/server/markup_text.h"
#include "q4t/io/base64.h"
#include "q4t/io/inflate.h"
#include "q4t/io/zip_decode.h"
#include "q4t/server/skill_worker.h"

#include <unistd.h>

#include <chrono>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <map>

#include "../src/server/object_protocol.h"
#include "q4t/server/file_document_worker.h"
#include "q4t/test.h"

namespace {
using namespace q4t::server;
using namespace q4t::server::file_detail;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
using Inputs = std::map<std::string, std::string>;
BinaryAccess Access() { return {"package-fixture", Clock::now() + 2s, {}}; }

bool Check(std::string_view mode, const Inputs& inputs) {
  const auto input = [&](const char* name) -> const std::string& {
    return inputs.at(name);
  };
  if (mode == "zip") {
    for (const char* name : {"valid.zip", "zip64.zip"}) {
      Package result;
      const auto reply = ReadPackage(input(name), {}, Access(), &result);
      if (!reply.ok())
        std::printf("container %s: %s\n", name, reply.code.c_str());
      Q4T_CHECK(reply.ok() && result.size() == 2 &&
                result[0].name == "word/document.xml" &&
                result[0].bytes == "<doc>真实 😀 &amp; text</doc>" &&
                result[1].bytes == "<Relationships/>");
    }
    return true;
  }
  if (mode == "names") {
    for (const char* name :
         {"duplicate.zip", "escape.zip", "symlink.zip", "encrypted.zip"}) {
      Package result = {{"stale", "data"}};
      Q4T_CHECK(ReadPackage(input(name), {}, Access(), &result).http_status ==
                    400 &&
                result.empty());
    }
    return true;
  }
  if (mode == "corruption") {
    for (const char* name : {"crc.zip", "truncated.zip"}) {
      Package result;
      Q4T_CHECK(ReadPackage(input(name), {}, Access(), &result).http_status ==
                    400 &&
                result.empty());
    }
    return true;
  }
  if (mode == "capacity") {
    Package result;
    PackageLimits limits;
    limits.max_entry_bytes = 1024;
    Q4T_CHECK(ReadPackage(input("expanded.zip"), limits, Access(), &result)
                      .http_status == 413 &&
              result.empty());
    limits = {};
    limits.max_bytes = 33;
    Q4T_CHECK(ReadPackage(input("valid.zip"), limits, Access(), &result)
                      .http_status == 413 &&
              result.empty());
    limits = {};
    limits.max_entries = 1;
    Q4T_CHECK(ReadPackage(input("valid.zip"), limits, Access(), &result)
                      .http_status == 413 &&
              result.empty());
    auto access = Access();
    int checks = 0;
    access.cancelled = [&] { return ++checks == 3; };
    Q4T_CHECK(
        ReadPackage(input("valid.zip"), {}, access, &result).http_status ==
            499 &&
        result.empty());
    access = Access();
    access.deadline = Clock::now();
    Q4T_CHECK(
        ReadPackage(input("valid.zip"), {}, access, &result).http_status ==
        408);
    return true;
  }
  if (mode == "xml") {
    std::vector<XmlNode> nodes;
    const auto visit = [&](const XmlNode& node) {
      nodes.push_back(node);
      return ObjectReply{};
    };
    Q4T_CHECK(
        VisitXml("<a:root xmlns:a='urn:test' a:id='one' plain='two'>"
                 "真实 &amp; 😀<a:empty/><a:child>  text\n</a:child></a:root>",
                 {}, Access(), visit)
            .ok());
    Q4T_CHECK(
        nodes.size() == 8 && nodes[0].space == "urn:test" &&
        nodes[0].Attribute("id", "urn:test") == "one" &&
        nodes[0].Attribute("plain") == "two" && nodes[1].value == "真实 & 😀" &&
        nodes[2].kind == XmlKind::kStart && nodes[3].kind == XmlKind::kEnd &&
        nodes[5].value == "  text\n" && nodes[7].depth == 0);
    nodes.clear();
    std::string utf16("\xff\xfe", 2);
    for (char c : std::string("<r>UTF16</r>")) {
      utf16 += c;
      utf16 += '\0';
    }
    Q4T_CHECK(VisitXml(utf16, {}, Access(), visit).ok() && nodes.size() == 3 &&
              nodes[1].value == "UTF16");
    return true;
  }
  if (mode == "entities") {
    for (const char* xml :
         {"<!DOCTYPE r SYSTEM 'file:///etc/hostname'><r/>",
          "<!DOCTYPE r [<!ENTITY x SYSTEM 'http://127.0.0.1/x'>]><r>&x;</r>",
          "<!DOCTYPE r [<!ENTITY x 'expanded'>]><r>&x;</r>",
          "<r>&undefined;</r>"}) {
      std::string text;
      const auto reply = VisitXml(xml, {}, Access(), [&](const XmlNode& node) {
        text += node.value;
        return ObjectReply{};
      });
      Q4T_CHECK(reply.http_status == 400 && text.empty());
    }
    return true;
  }
  if (mode == "encoding") {
    std::string text;
    auto capture = [&](const XmlNode& node) {
      text += node.value;
      return ObjectReply{};
    };
    Q4T_CHECK(VisitXml("<?xml version='1.0' encoding='GBK'?>"
                       "<r>\xb4\xba\xbd\xda</r>",
                       {}, Access(), capture)
                  .ok() &&
              text == "春节");
    for (bool big : {true, false}) {
      for (int width : {2, 4}) {
        const auto name = std::string(width == 2 ? "UTF-16" : "UTF-32");
        const auto exact = name + (big ? "BE" : "LE");
        auto alias = exact;
        alias.erase(3, 1);
        for (const auto& label : {name, exact, alias, alias.substr(0, 5),
                                  name + (big ? "LE" : "BE"),
                                  std::string("bogus"), std::string("utf-8")}) {
          std::string input;
          auto put = [&](unsigned c) {
            for (int i = 0; i < width; ++i)
              input += char(c >> (8 * (big ? width - 1 - i : i)));
          };
          put(0xfeff);
          for (char c :
               "<?xml version='1.0' encoding='" + label + "'?><r>ok</r>")
            put(c);
          text.clear();
          auto reply = VisitXml(input, {}, Access(), capture);
          if (label == exact || label == name || label == alias ||
              label == alias.substr(0, 5)) {
            Q4T_CHECK(reply.ok() && text == "ok");
          } else {
            Q4T_CHECK(reply.http_status == 400 && text.empty());
          }
        }
      }
    }
    return true;
  }
  if (mode == "xml_scope") {
    std::vector<XmlNode> events;
    auto record = [&](const auto& node) {
      events.push_back(node);
      return ObjectReply{};
    };
    Q4T_CHECK(
        VisitXml(
            "<?xml version='1.0'?><a xmlns='urn:outer' xmlns:p='urn:origin'>"
            "<p:b id='a\r\nb&#x9;c' p:id='X' xmlns:p='urn:override'/>"
            "<p:c><![CDATA[one]]><![CDATA[two]]>&lt;&#x1F642;</p:c></a>",
            {}, Access(), record)
            .ok());
    Q4T_CHECK(events.size() == 8 && events[0].space == "urn:outer" &&
              events[1].space == "urn:override" &&
              events[1].Attribute("id") == "a b\tc" &&
              events[1].Attribute("id", "urn:override") == "X" &&
              events[2].kind == XmlKind::kEnd &&
              events[2].space == "urn:override" &&
              events[3].space == "urn:origin" && events[4].value == "onetwo" &&
              events[5].value == "<🙂" && events.back().space == "urn:outer");
    return true;
  }
  if (mode == "xml_controls") {
    auto ignore = [](const auto&) { return ObjectReply{}; };
    for (auto raw :
         {"<r x='q' x='z'/>", "<r>&#0;</r>", "<r>&#xD800;</r>", "<r>]]></r>",
          "<r><!-- a -- b --></r>", "<?xml encoding='utf-8'?><r/>",
          "<r a='<'/>", "<r>\xc0\x80</r>"})
      Q4T_CHECK(VisitXml(raw, {}, Access(), ignore).http_status == 400);
    PackageLimits limits;
    limits.max_xml_nodes = 2;
    Q4T_CHECK(VisitXml("<r><!--comment--></r>", limits, Access(), ignore)
                  .http_status == 413);
    Q4T_CHECK(VisitXml("<r/>", limits, Access(), ignore).ok());
    limits = {};
    limits.max_bytes = 4;
    Q4T_CHECK(VisitXml("<r>&#x1f642;</r>", limits, Access(), ignore).ok());
    Q4T_CHECK(VisitXml("<r a='X'>&#x1f642;</r>", limits, Access(), ignore)
                  .http_status == 413);
    return true;
  }
  if (mode == "xml_limits") {
    const auto ignore = [](const XmlNode&) { return ObjectReply{}; };
    for (const char* bad : {"<r><p></r>", "<r/>tail", "<r/><another/>"})
      Q4T_CHECK(VisitXml(bad, {}, Access(), ignore).http_status == 400);
    PackageLimits limits;
    limits.max_xml_depth = 1;
    Q4T_CHECK(VisitXml("<r><c><too_deep/></c></r>", limits, Access(), ignore)
                  .http_status == 413);
    limits = {};
    limits.max_xml_nodes = 2;
    Q4T_CHECK(VisitXml("<r>value</r>", limits, Access(), ignore).http_status ==
              413);
    limits = {};
    limits.max_bytes = 3;
    Q4T_CHECK(
        VisitXml("<r id='four'/>", limits, Access(), ignore).http_status ==
        413);
    return true;
  }
  if (mode == "xml_cancel") {
    size_t seen = 0;
    const auto stopped =
        VisitXml("<r><one/><two/></r>", {}, Access(), [&](const XmlNode&) {
          ++seen;
          return Error(409, "fixture_stop", "stop");
        });
    Q4T_CHECK(stopped.code == "fixture_stop" && seen == 1);
    auto access = Access();
    int checks = 0;
    access.cancelled = [&] { return ++checks == 3; };
    Q4T_CHECK(VisitXml("<r><one/><two/></r>", {}, access, [](const XmlNode&) {
                return ObjectReply{};
              }).http_status == 499);
    return true;
  }
  return false;
}

bool Run(const char* mode) {
  GrammarControl control;
  control.domain = IsolatedWorkerDomain::kFileParse;
  control.counters = std::make_shared<GrammarWorkerCounters>();
  std::unique_ptr<detail::GrammarProcess> worker;
  const std::string entry = std::string("--package-fixture-") + mode;
  Q4T_CHECK(detail::GrammarProcess::Start(entry.c_str(), control, &worker));
  std::string output;
  Q4T_CHECK(worker->CollectOutput(&output, 65536, Clock::now() + 5s));
  if (!output.ends_with("PACKAGE_OK\n")) std::fputs(output.c_str(), stderr);
  Q4T_CHECK(output.ends_with("PACKAGE_OK\n") && control.counters->active == 0 &&
            control.counters->started == 1 && control.counters->reaped == 1);
  return true;
}
}  // namespace

int PackageFixture(int argc, char** argv) {
  const std::string_view prefix = "--package-fixture-";
  if (argc < 2 || !std::string_view(argv[1]).starts_with(prefix)) return -1;
  if (!detail::EnterGrammarWorker(argc, argv)) return 2;
  Inputs inputs;
  const auto root =
      std::filesystem::path(__FILE__).parent_path() / "fixtures/file_package";
  for (const auto& path : std::filesystem::directory_iterator(root)) {
    if (path.path().extension() != ".zip") continue;
    std::ifstream file(path.path(), std::ios::binary);
    inputs[path.path().filename().string()] =
        std::string(std::istreambuf_iterator<char>(file), {});
  }
  markup::PrepareEncoding({});
  if (dup2(3, 1) != 1 || dup2(3, 2) != 2 ||
      !detail::EnterNativeDocumentSandbox())
    return 2;
  const bool ok =
      Check(std::string_view(argv[1]).substr(prefix.size()), inputs);
  std::puts(ok ? "PACKAGE_OK" : "PACKAGE_FAILED");
  return 0;
}

Q4T_TEST(file_package_isolated_deflate_zip64_and_original_bytes) {
  return Run("zip");
}
Q4T_TEST(file_package_rejects_alias_names_links_and_encryption) {
  return Run("names");
}
Q4T_TEST(file_package_requires_crc_and_complete_central_directory) {
  return Run("corruption");
}
Q4T_TEST(file_package_bounds_expansion_entry_count_and_cancellation) {
  return Run("capacity");
}
Q4T_TEST(file_package_xml_preserves_expanded_names_unicode_and_whitespace) {
  return Run("xml");
}
Q4T_TEST(file_package_xml_rejects_dtd_and_external_internal_entities) {
  return Run("entities");
}
Q4T_TEST(file_package_xml_rejects_damage_and_bounded_structure) {
  return Run("xml_limits");
}
Q4T_TEST(file_package_xml_stops_on_callback_error_and_cancellation) {
  return Run("xml_cancel");
}

Q4T_TEST(file_package_native_zip_exact_budget_and_cancellation) {
  const Package input = {{"root/目录/a.txt", std::string(360000, 'A')},
                         {"root/image.bin", std::string("a\0b", 3)},
                         {"root/empty", ""}};
  std::string archive;
  Q4T_CHECK(WriteSkillZip(input, Access(), 65536, &archive).ok());
  std::string previous = "keep";
  Q4T_CHECK(WriteSkillZip(input, Access(), archive.size() - 1, &previous)
                    .http_status == 413 &&
            previous == "keep");
  Q4T_CHECK(WriteSkillZip(input, Access(), archive.size(), &previous).ok() &&
            previous == archive);
  Package result;
  Q4T_CHECK(ReadPackage(archive, {}, Access(), &result).ok() &&
            result.size() == 3);
  for (size_t i = 0; i < input.size(); ++i) {
    Q4T_CHECK(input[i].name == result[i].name &&
              input[i].bytes == result[i].bytes);
  }
  auto stopped = Access();
  int polls = 0;
  stopped.cancelled = [&] { return ++polls >= 8; };
  Q4T_CHECK(ReadPackage(archive, {}, stopped, &result).http_status == 499 &&
            result.empty());
  const auto central = archive.find("PK\1\2");
  const auto descriptor = archive.find("PK\7\10");
  Q4T_CHECK(central != archive.npos && descriptor != archive.npos);
  for (size_t offset :
       {size_t{30}, size_t{8}, central + 16, central + 42, descriptor + 4,
        descriptor + 8, descriptor + 12, archive.size() - 10}) {
    auto broken = archive;
    broken[offset] ^= 1;
    Q4T_CHECK(ReadPackage(broken, {}, Access(), &result).http_status == 400 &&
              result.empty());
  }
  return true;
}

Q4T_TEST(file_package_deflate_checks_eof_distance_and_output_ownership) {
  std::string output = "unchanged";
  // A fixed block cannot start with a backreference. BTYPE=3 is reserved.
  for (auto bad :
       {std::string("\x03\x02\0", 3), std::string("\x07", 1),
        std::string("\x03\0\0", 3), std::string("\x01\0\0\0\0", 5)}) {
    Q4T_CHECK(!q4t::io::InflateRaw(bad, 0, {}, &output) &&
              output == "unchanged");
  }
  Q4T_CHECK(
      q4t::io::InflateRaw(std::string_view("\x03\0", 2), 0, {}, &output) &&
      output.empty());
  return true;
}

Q4T_TEST(file_package_native_compression_methods_check_exact_end_and_cancel) {
  using namespace q4t::io;
  std::string expected;
  for (int i = 0; i < 80; ++i) expected += "Native ZIP 1234\n";
  const std::string_view packed[] = {
      "QlpoOTFBWSZTWdhUq9UAAWffgAAQQAA8AAAhQBAiIAUAIABwUwAAFKoABpsE5CeB"
      "NQmwTcJwE7CchOgm4TsJgJgJ8EwE/F3JFOFCQ2FSr1Q=",
      "CQQFAF0AAIAAACcYSoarujMpBPry5IWHuIexeZTEF9xBcKvkH8Khr///nLAAAA==",
      "/Td6WFoAAATm1rRGAgAhARYAAAB0L+Wj4AT/AB5dACcYSoarujMpBPry5IWHuIex"
      "eZTEF9xBcKvkHuiaAAAAANFMjn3pCpMoAAE6gAoAAADgoO+4scRn+wIAAAAABFla",
      "KLUv/QRYxQAAgE5hdGl2ZSBaSVAgMTIzNAoBANqZfy4B0jR9sw=="};
  for (int i = 0; i < 4; ++i) {
    std::string compressed, output;
    Q4T_CHECK(DecodeBase64(packed[i], 4096, &compressed));
    auto decode = [&](const ZipActive& active) {
      switch (i) {
        case 0:
          return ReadBzip2(compressed, expected.size(), active, &output);
        case 1:
          return ReadZipLzma(compressed, expected.size(), true, active,
                             &output);
        case 2:
          return ReadZipXz(compressed, expected.size(), active, &output);
        default:
          return ReadZipZstd(compressed, expected.size(), active, &output);
      }
    };
    Q4T_CHECK(decode({}) == ZipDecoded::kOk && output == expected);
    output = "previous";
    Q4T_CHECK(decode([] { return false; }) == ZipDecoded::kInvalid &&
              output == "previous");
    compressed.pop_back();
    Q4T_CHECK(decode({}) == ZipDecoded::kInvalid && output == "previous");
  }
  return true;
}

Q4T_TEST(file_package_zstd_restarts_each_frame_and_bounds_total_bytes) {
  using namespace q4t::io;
  // Two independent three-byte raw blocks, and a skippable frame.
  const std::string frame("\x28\xb5\x2f\xfd\x20\x03\x19\0\0", 9);
  const std::string skip("\x5f\x2a\x4d\x18\x03\0\0\0xyz", 11);
  const auto stream = skip + frame + "abc" + skip + frame + "def" + skip;
  std::string output;
  Q4T_CHECK(ReadZipZstd(stream, 6, {}, &output) == ZipDecoded::kOk &&
            output == "abcdef");
  for (size_t expected : {0, 3, 5, 7}) {
    Q4T_CHECK(ReadZipZstd(stream, expected, {}, &output) ==
                  ZipDecoded::kInvalid &&
              output == "abcdef");
  }
  Q4T_CHECK(ReadZipZstd(stream.substr(0, stream.size() - 1), 6, {}, &output) ==
                ZipDecoded::kInvalid &&
            output == "abcdef");
  return true;
}

Q4T_TEST(file_package_empty_zip64_descriptor_is_never_read_as_zip32) {
  // A streaming writer can select ZIP64 before knowing a member is empty.
  for (auto encoded :
       {"UEsDBC0ACAAAAAAAIQAAAAAA//////////8EABQAZmlsZQEAEAAAAAAAAAAAAAAA"
        "AAAAAAAAUEsHCAAAAAAAAAAAAAAAAAAAAAAAAAAAUEsBAi0DLQAIAAAAAAAhAAAA"
        "AAAAAAAAAAAAAAQAAAAAAAAAAAAAAIABAAAAAGZpbGVQSwUGAAAAAAEAAQAyAAAA"
        "TgAAAAAA",
        "UEsDBC0ACAAIAAAAIQAAAAAA//////////8EABQAZmlsZQEAEAAAAAAAAAAAAAAA"
        "AAAAAAAAAwBQSwcIAAAAAAIAAAAAAAAAAAAAAAAAAABQSwECLQMtAAgACAAAACEA"
        "AAAAAAIAAAAAAAAABAAAAAAAAAAAAAAAgAEAAAAAZmlsZVBLBQYAAAAAAQABADIA"
        "AABQAAAAAAA="}) {
    std::string archive;
    Q4T_CHECK(q4t::io::DecodeBase64(encoded, 1024, &archive));
    Package data;
    Q4T_CHECK(ReadPackage(archive, {}, Access(), &data).ok() &&
              data.size() == 1 && data.front().bytes.empty());
    const auto offset = archive.find("PK\7\10");
    Q4T_CHECK(offset != archive.npos && offset + 24 < archive.size());
    auto broken = archive;
    broken[offset + 16] ^= 1;
    Q4T_CHECK(ReadPackage(broken, {}, Access(), &data).http_status == 400 &&
              data.empty());
    // Remove only the last eight bytes, preserving the remaining directory.
    archive.erase(offset + 16, 8);
    archive[archive.size() - 6] = static_cast<char>(offset + 16);
    Q4T_CHECK(ReadPackage(archive, {}, Access(), &data).http_status == 400 &&
              data.empty());
  }
  return true;
}

Q4T_TEST(file_package_unicode_path_uses_local_identity_before_deduplication) {
  // Each Unicode path field includes the CRC of the original name.
  auto check = [](std::string_view encoded, std::string_view expected) {
    std::string archive;
    if (!q4t::io::DecodeBase64(encoded, 1024, &archive)) return false;
    Package files;
    const auto reply = ReadPackage(archive, {}, Access(), &files);
    if (expected.empty()) return reply.http_status == 400 && files.empty();
    return reply.ok() && files.size() == 1 && files[0].name == expected;
  };
  Q4T_CHECK(
      check("UEsDBBQAAAAAAAAAIQCnnTBGAwAAAAMAAAAIABAAZG9jL25hbWV1cAwAAR8p6/5k"
            "b2Mv5paHcTR0UEsBAhQDFAAAAAAAAAAhAKedMEYDAAAAAwAAAAgAAAAAAAAAAAAA"
            "AKSBAAAAAGRvYy9uYW1lUEsFBgAAAAABAAEANgAAADkAAAAAAA==",
            "doc/文"));
  Q4T_CHECK(
      check("UEsDBBQAAAAAAAAAIQCnnTBGAwAAAAMAAAAIAAAAZG9jL25hbWVxNHRQSwECFAMU"
            "AAAAAAAAACEAp50wRgMAAAADAAAACAAQAAAAAAAAAAAApIEAAAAAZG9jL25hbWV1"
            "cAwAAR8p6/5kb2Mv5paHUEsFBgAAAAABAAEARgAAACkAAAAAAA==",
            "doc/name"));
  Q4T_CHECK(
      check("UEsDBBQAAAAAAAAAIQCnnTBGAwAAAAMAAAAIABAAZG9jL25hbWV1cAwAAR8p6/5k"
            "b2Mv5paHcTR0UEsBAhQDFAAAAAAAAAAhAKedMEYDAAAAAwAAAAgAFQAAAAAAAAAA"
            "AKSBAAAAAGRvYy9uYW1ldXARAAEfKev+ZG9jL2NvbmZsaWN0UEsFBgAAAAABAAEA"
            "SwAAADkAAAAAAA==",
            ""));
  Q4T_CHECK(
      check("UEsDBBQAAAAAAAAAIQCnnTBGAwAAAAMAAAAIABAAZG9jL25hbWV1cAwAAR8p6/5k"
            "b2Mv5paHcTR0UEsDBBQAAAAAAAAAIQCnnTBGAwAAAAMAAAAJABAAZG9jL290aGVy"
            "dXAMAAG3VZO9ZG9jL+aWh3E0dFBLAQIUAxQAAAAAAAAAIQCnnTBGAwAAAAMAAAAI"
            "AAAAAAAAAAAAAACkgQAAAABkb2MvbmFtZVBLAQIUAxQAAAAAAAAAIQCnnTBGAwAA"
            "AAMAAAAJAAAAAAAAAAAAAACkgTkAAABkb2Mvb3RoZXJQSwUGAAAAAAIAAgBtAAAA"
            "cwAAAAAA",
            ""));
  return true;
}

Q4T_TEST(file_package_ppmd_uses_one_bounded_worker) {
  // Existing text.odt fixture, with content.xml compressed using PPMd.
  FileInputContent input;
  input.filename = "text.odt";
  Q4T_CHECK(q4t::io::DecodeBase64(
      "UEsDBD8AAAAAAAAAIQBexjIMJwAAACcAAAAIAAAAbWltZXR5cGVhcHBsaWNhdGlv"
      "bi92bmQub2FzaXMub3BlbmRvY3VtZW50LnRleHRQSwMEPwAAAGIAAAAhAExWsfG4"
      "AAAAAAIAAAsAAABjb250ZW50LnhtbAcAPDT7q5TcQ00aSTabVT27YMdeVxdFeI7K"
      "xRAYIU0eRVI3J9Nc+lfjLD0V7xFMbLJvTgG2D6PyzgY65kPv/qaEHd3oM+Hi5L7K"
      "EIjALbPeTTX45WiFhE3EHnKWPgDVxJHWv8ncdwGKDh3p2nUILkwyMA/K+yA36Pch"
      "MlL+itRyKev68t4jT2UyndibH1qQ1uCsu0X3+WIkdf9fbFfwt8JQBWcEK61ManSP"
      "39XOtQwDiaajEH7QRABQSwECPwM/AAAAAAAAACEAXsYyDCcAAAAnAAAACAAAAAAA"
      "AAAAAAAApIEAAAAAbWltZXR5cGVQSwECPwM/AAAAYgAAACEATFax8bgAAAAAAgAA"
      "CwAAAAAAAAAAAAAApIFNAAAAY29udGVudC54bWxQSwUGAAAAAAIAAgBvAAAALgEA"
      "AAAA",
      4096, &input.bytes));
  Package data;
  Q4T_CHECK(ReadPackage(input.bytes, {}, Access(), &data).ok() &&
            data.size() == 2);
  GrammarControl control;
  control.counters = std::make_shared<GrammarWorkerCounters>();
  FileDocument text;
  auto reply = ParseNativeFileDocument(input, {}, Access(), &text, control);
  Q4T_CHECK(reply.ok() && text.text == "真实   spaces\ttab\nline\n");
  Q4T_CHECK(control.counters->started == 1 && control.counters->reaped == 1 &&
            control.counters->active == 0);
  // A single SKILL.md entry using PPMd.
  SkillPackage request, result;
  Q4T_CHECK(q4t::io::DecodeBase64(
      "UEsDBD8AAABiAAAAIQDxOqHzOwAAAPcAAAAPAAAAc2FtcGxlL1NLSUxMLm1kBwAt"
      "ATJbizXYHIkSD+iNTZUtiG9hGsrBlt00STWGeNpJqJkCXDYKkeKuwEXcWk789Vzo"
      "1q8AX0pBuwBQSwECPwM/AAAAYgAAACEA8Tqh8zsAAAD3AAAADwAAAAAAAAAAAAAA"
      "pIEAAAAAc2FtcGxlL1NLSUxMLm1kUEsFBgAAAAABAAEAPQAAAGgAAAAAAA==",
      4096, &request.archive));
  Q4T_CHECK(ProcessSkillPackage(request, true, Access(), &result).ok());
  Q4T_CHECK(result.name == "sample" && result.description == "preserve" &&
            result.archive == request.archive && result.files.size() == 1);
  return true;
}

Q4T_TEST(file_package_randomized_bzip2_reverses_bits_before_runs) {
  using namespace q4t::io;
  std::string packed, unit, plain, out = "keep";
  Q4T_CHECK(DecodeBase64("YWJjZGVmZ2lqMzQ1", 128, &unit));
  for (int i = 0; i < 140; ++i) plain += unit;
  Q4T_CHECK(DecodeBase64(
      "QlpoOTFBWSZTWXCJieCAAOSJAA4Af7AgAHBANAAUpQAHxQwoaFDUobpvkBwUOSh0"
      "UOyh4nuRmVKwofFD8XckU4UJBwiYngA=",
      4096, &packed));
  auto read = [&](size_t n, const ZipActive& active = {}) {
    return ReadBzip2(packed, n, active, &out);
  };
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kOk && out == plain);
  out = "unchanged";
  Q4T_CHECK(read(plain.size(), [] { return false; }) == ZipDecoded::kInvalid);
  Q4T_CHECK(read(plain.size() - 1) == ZipDecoded::kInvalid);
  Q4T_CHECK(read(plain.size() + 1) == ZipDecoded::kInvalid);
  packed.push_back('x');
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kInvalid);
  packed.resize(packed.size() - 2);
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kInvalid);

  Q4T_CHECK(out == "unchanged");
  return true;
}

Q4T_TEST(file_package_ppmd_requires_exact_termination_and_valid_properties) {
  using namespace q4t::io;
  std::string packed, unit, plain, out = "keep";
  Q4T_CHECK(DecodeBase64("VGhvciBQUG0gMTIzNAo=", 128, &unit));
  for (int i = 0; i < 140; ++i) plain += unit;
  Q4T_CHECK(
      DecodeBase64("CxBUFkkWMNONbsWyr53nngyfVgAAA6D+jcoA", 4096, &packed));
  auto read = [&](size_t n, const ZipActive& active = {}) {
    return ReadZipPpmd(packed, n, active, &out);
  };
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kOk && out == plain);
  out = "unchanged";
  Q4T_CHECK(read(plain.size(), [] { return false; }) == ZipDecoded::kInvalid);
  Q4T_CHECK(read(plain.size() - 1) == ZipDecoded::kInvalid);
  Q4T_CHECK(read(plain.size() + 1) == ZipDecoded::kInvalid);
  packed.push_back('x');
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kInvalid);
  packed.resize(packed.size() - 2);
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kInvalid);
  packed.push_back(0);
  packed[1] = 0x30;
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kInvalid);
  packed[0] = packed[1] = 0;
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kInvalid);
  Q4T_CHECK(out == "unchanged");
  return true;
}

Q4T_TEST(file_package_xz_arm64_page_and_link_then_delta) {
  using namespace q4t::io;
  std::string packed, unit, plain, out = "keep";
  Q4T_CHECK(DecodeBase64("AAEAlAMBAJADNP/w", 128, &unit));
  for (int i = 0; i < 140; ++i) plain += unit;
  Q4T_CHECK(DecodeBase64(
      "/Td6WFoAAAFpIt42BAIKBAAQAAADARIhARAAAOOvqRLgBo8BQ10AAAF8PlSWPOOv"
      "1k2fuZWU0cTiGr3AEcg9ir08HXZHw8ptewuF7vXuq8wPD0lIJ8LuSyMNEcpln5AO"
      "kGOhxfuymOrktGVaonJ6bUeyU5aOI3WJ1rR6tzLk8iLb+kDMyOXmHrCsZkBIL19z"
      "yqlda7ypivjlJEL7MadNpY/q+z8K/yk+8j2Uny0J2JYyVojSqCAMURwuLyP20ZxM"
      "LVnRjbDDcdQtxRd3hD1KFwpWAaRqwaiNYiNgtZCC4+biglElwS6R0oYZh/gmowlG"
      "MYwabeUCpzpJTdhwuaqnqkypEKGI2Y/fewRfM+vfbK2uN9FNNsxO+zwAlR62X3dh"
      "B1yCfGdBVl48hQcwK4FWfr33egC5AfHgoMpQ8x0WiogK6PGoTZO/LLhww8kz8aFS"
      "xfrAz34b7oW+QLCQzP0absPp772Cy8C/lyQAACh4S+gAAeMCkA0AAGac3Zw+MA2L"
      "AgAAAAABWVo=",
      4096, &packed));
  auto read = [&](size_t n, const ZipActive& active = {}) {
    return ReadZipXz(packed, n, active, &out);
  };
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kOk && out == plain);
  out = "unchanged";
  Q4T_CHECK(read(plain.size(), [] { return false; }) == ZipDecoded::kInvalid);
  Q4T_CHECK(read(plain.size() - 1) == ZipDecoded::kInvalid);
  Q4T_CHECK(read(plain.size() + 1) == ZipDecoded::kInvalid);
  packed.push_back('x');
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kInvalid);
  packed.resize(packed.size() - 2);
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kInvalid);

  Q4T_CHECK(out == "unchanged");
  return true;
}

Q4T_TEST(file_package_xz_x86_overlapping_displacements_then_delta) {
  using namespace q4t::io;
  std::string packed, unit, plain, out = "keep";
  Q4T_CHECK(DecodeBase64("6OkBAAD/6Onp6AAAAAA=", 128, &unit));
  for (int i = 0; i < 140; ++i) plain += unit;
  Q4T_CHECK(DecodeBase64(
      "/Td6WFoAAAFpIt42BAIEBACAAAADARIhARAAADcLJQDgB6cCx10AdDuLoASYkcZ0"
      "0IoQ7HCvAvw52Q7zi32YaJKmXaWO2NwrkzDpNnJXiMOIg4VFrjRWIdq9mMgwJVP8"
      "3Lq+BOi7aWAwJQqO9dVgd9DSeiamTrttfcNMifJtmkSdx0SqivZLm6Sd1vtQZ34m"
      "S3FJ9baKnnAV91WH7tHOrHJWboGQKbblTYWnr4CY9sCi4HHZxQvjppfTcEctfZvJ"
      "NmRgHhFXJySpGFQP3HHAknGFs7WiRLAtg4UwLvtO9qcHJwGS6nMQE9ZIfnyUCLIG"
      "yRBuaByaAACG5d8QfP2/teCITIKVDRlLv+WtDiBzsuph+BFIDp2OE0af9JJdcZ8/"
      "DSt0QVdGQDawdksRF8Shs3L3gaD5pBQ6aDXF/zNMNsIHrLdP0dsW/l6bMOm6UwAR"
      "lmNktTlaSKPhJFkS+i1cr2HGsbfrQRmKb6sB7zCtDjH+WFQFHtGrhmvBH9uIS9i/"
      "+L3KllVB+h9orr9kE5HAsGKYEW/of/EkkDyD3GsWQLgvlotk7BEDuPEIlRZpGXE0"
      "vBirCUwQzznaYBgAzSjWqplK3Cls1XrxMHhvABoRsneV1pDrwtGbv0+YmjFgusmh"
      "ryBBL6M7/HeO3hDGibSJrPEETIXuxACVav+R7uZR6KUHyyZyGXsuWRTKW5Bz5bZt"
      "U9NoNcSJ3pm63wC0jawK6hT2fKXuMBJvIBaKldUdnIY7ggAQpchwxrg6hQkeuk98"
      "Da5v0Ut7ddSr9hlHkMEqDxd7IDI6Nc6iUNQRCBRrnZSygP2GtCT72sJBgKFpZRjV"
      "S3k8LsPOKc3q8N0QZKnzFXDk1iTH7OqRlRuaxjPHJTyBDXg+7Gm1q+4zn7SbZN/p"
      "ftQB2oUP90MYbSr7Lpx4nrS9hxhHHwTob3fk74m1/cEwiLqKHebsWh3MCKFSto36"
      "Jik6ZLADEnVnWAsAAL9/AeffgqZmW+igBarF+RcAAADSUaCYAAHnBagPAABABneD"
      "PjANiwIAAAAAAVla",
      4096, &packed));
  auto read = [&](size_t n, const ZipActive& active = {}) {
    return ReadZipXz(packed, n, active, &out);
  };
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kOk && out == plain);
  out = "unchanged";
  Q4T_CHECK(read(plain.size(), [] { return false; }) == ZipDecoded::kInvalid);
  Q4T_CHECK(read(plain.size() - 1) == ZipDecoded::kInvalid);
  Q4T_CHECK(read(plain.size() + 1) == ZipDecoded::kInvalid);
  packed.push_back('x');
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kInvalid);
  packed.resize(packed.size() - 2);
  Q4T_CHECK(read(plain.size()) == ZipDecoded::kInvalid);

  Q4T_CHECK(out == "unchanged");
  return true;
}

Q4T_TEST(file_package_xml_namespace_rebinding_end_events_and_cdata) {
  return Run("xml_scope");
}
Q4T_TEST(file_package_xml_strict_controls_and_decoded_byte_budget) {
  return Run("xml_controls");
}

Q4T_TEST(file_package_xml_legacy_and_wide_encoding_declarations) {
  return Run("encoding");
}
