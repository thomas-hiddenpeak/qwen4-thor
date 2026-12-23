#include "q4t/server/vector_stores.h"

#include <algorithm>

#include "q4t/model/embedding_config.h"
#include "q4t/server/files.h"
#include "vector_stores_internal.h"

namespace q4t::server {
using namespace vector_store_detail;

namespace vector_store_detail {
ObjectReply ReadBudget::Admit(uint64_t transient) {
  // Every source is bounded by the validated snapshot, corpus and query
  // limits. Retain the same small-read exemption as the object IPC path.
  const uint64_t total = retained_ + parent_ + transient;
  if (!memory_ || total <= (64ULL << 10)) return {};
  if (memory_->GrowGuardedTo(total) && memory_->CheckRemaining(total))
    return {};
  return Error(503, "vector_read_memory_exhausted",
               "Insufficient memory to read the vector store");
}

ObjectReply ReadBudget::Parent(const Json& store) {
  // One corpus root stays live while ReadIndex rechecks two revisions.
  parent_ = 3 * responses_detail::MeasureInputJson(store).capacity;
  return Admit(0);
}

ObjectReply ReadBudget::Snapshot(uint64_t metadata, uint64_t payload) {
  // V1 metadata has four named integer fields per range. Include the JSON
  // tree and vector growth, the encoded segment and its decoded floats,
  // and temporary normalization while verifying the text.
  index_ = 32 * metadata + 3 * payload;
  return Admit(index_);
}

ObjectReply ReadBudget::Chunks(const VectorIndex& index,
                               const Json& attributes) {
  const auto attr = responses_detail::MeasureInputJson(attributes);
  // Charge repeated metadata and overlapping text per chunk, before the
  // copies are made. Account for local, combined and growing vector storage.
  for (const auto& chunk : index.chunks) {
    const auto& range = chunk.range;
    retained_ += 4 * sizeof(VectorSearchChunk) + index.identity.file_id.size() +
                 index.identity.filename.size() + 64 + attr.capacity +
                 range.byte_end - range.byte_begin +
                 chunk.embedding.size() * sizeof(float);
  }
  return Admit(index_);
}

ObjectReply ReadBudget::Content(const Json& text) {
  responses_detail::ReadFootprint output{8 * sizeof(Json), 160};
  output.Add(text);
  return Admit(index_ + output.GuardedBytes());
}

ObjectReply ReadBudget::Search(const VectorSearchPlan& plan,
                               std::span<const VectorSearchChunk> chunks) {
  parent_ = 0;
  // A rewrite can fill the entire query byte budget. Account before any
  // callbacks. The ranker's term limit includes both queries and documents.
  uint64_t query = 0, text = 0;
  for (const auto& q : plan.queries) query += q.size();
  if (plan.rewrite_query) query = 64ULL << 10;
  uint64_t rank = query * 8;
  uint64_t reply = 0;
  // Conservatively plan the largest K public rows, independent of score.
  // The ranker validates K in [1, 50] before the corpus is read.
  std::vector<uint64_t> largest;
  largest.reserve(plan.max_results);
  for (const auto& chunk : chunks) {
    text += chunk.text.size();
    const uint64_t strings =
        chunk.text.size() + chunk.file_id.size() + chunk.filename.size();
    const auto attr = responses_detail::MeasureInputJson(chunk.attributes);
    // Array growth, independent identity sets and rank vectors.
    rank += 512 + 2 * (chunk.file_id.size() + chunk.chunk_id.size());
    // A byte can expand to a six-byte JSON escape. Include transient
    // projected trees, the encoder and the HTTP or native tool output.
    const uint64_t row = 2 * (16 * sizeof(Json) + attr.capacity + strings) +
                         6 * (256 + attr.encoded + 6 * strings);
    if (largest.size() == plan.max_results) {
      if (largest.front() >= row) continue;
      std::pop_heap(largest.begin(), largest.end(), std::greater<>());
      reply -= largest.back();
      largest.pop_back();
    }
    reply += row;
    largest.push_back(row);
    std::push_heap(largest.begin(), largest.end(), std::greater<>());
  }
  if (!chunks.empty()) {
    rank += plan.queries.size() *
            (chunks.front().embedding.size() * sizeof(float) +
             model::EmbeddingConfig::kInputTokens * sizeof(int32_t));
    if (plan.ranker != "none") {
      // At most one lexical occurrence per input byte (a non-ASCII
      // codepoint and its pair consume at least two bytes). Both the
      // per-document and document-frequency maps can retain a key.
      const auto occurrences = std::min(kVectorSearchTerms, text + query);
      rank += 2 * 96 * occurrences + 4 * (text + query);
    }
  }
  return Admit(rank + reply);
}
}  // namespace vector_store_detail

ObjectReply VectorStores::ReadIndex(const BinaryAccess& access,
                                    const std::string& id,
                                    const std::string& file_id,
                                    VectorIndex* index, Json* attributes,
                                    ReadBudget* memory) {
  *index = {};
  *attributes = {};
  auto root = Read(access, id, true);
  if (!root.ok()) return root;
  auto member = ReadMember(access, root.value, file_id);
  if (!member.ok()) return member;
  const auto& data = *member.value.Find("data");
  const auto& file = *data.Find("file");
  if (file.GetString("status") != "completed")
    return Error(409, "vector_store_file_not_ready",
                 "File ingestion has not completed");
  // Files payloads are immutable; ownership and continued existence are
  // required even though a retained index could outlive source deletion.
  auto source = Files(objects_).Retrieve(access, file_id);
  if (!source.ok()) return source;
  VectorIndexIdentity identity;
  InputSnapshotRef reference;
  const auto* refs = data.GetArray("input_snapshots");
  if (!data.Find("index_identity") ||
      !ParseVectorIndexIdentity(*data.Find("index_identity"), &identity) ||
      !refs || refs->array.size() != 1 ||
      !refs->array.front().Find("snapshot") ||
      !ParseInputSnapshotReference(*refs->array.front().Find("snapshot"),
                                   &reference))
    return Corrupt();
  InputSnapshotStore snapshots(objects_);
  VectorIndex candidate;
  std::optional<ReadBudget> local;
  if (!memory) memory = &local.emplace(nullptr);
  auto reply = ReadVectorIndex(
      snapshots, access, reference, identity, &candidate,
      [&](uint64_t metadata, uint64_t payload) {
        // Published by Finish from the exact text and float counts.
        if (payload != static_cast<uint64_t>(file.GetInt("usage_bytes")))
          return Corrupt();
        return memory->Snapshot(metadata, payload);
      });
  if (!reply.ok()) return reply;
  auto final = Read(access, id, true);
  if (!final.ok()) return final;
  if (SearchRevision(final.value) != SearchRevision(root.value))
    return Error(409, "object_revision_conflict",
                 "Vector store changed during index read");
  source = Files(objects_).Retrieve(access, file_id);
  if (!source.ok()) return source;
  *attributes = *file.Find("attributes");
  *index = std::move(candidate);
  return {};
}

ObjectReply VectorStores::FileContent(const BinaryAccess& access,
                                      const std::string& id,
                                      const std::string& file_id,
                                      OptionalMemoryLease* memory) {
  ReadBudget budget(memory);
  VectorIndex index;
  Json attributes;
  auto reply = ReadIndex(access, id, file_id, &index, &attributes, &budget);
  if (!reply.ok()) return reply;
  // Return the actual canonical parsed text once, not duplicated overlap or
  // generated summaries. Full content is bounded by the immutable index.
  auto text = String(std::move(index.text));
  reply = budget.Content(text);
  if (!reply.ok()) return reply;
  return Result(Object({{"object", String("vector_store.file_content.page")},
                        {"data", Array({Object({{"type", String("text")},
                                                {"text", std::move(text)}})})},
                        {"has_more", Boolean(false)},
                        {"next_page", Json()}}));
}
}  // namespace q4t::server
