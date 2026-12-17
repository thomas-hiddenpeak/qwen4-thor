#include "q4t/server/file_document_worker.h"
#include "q4t/server/auxiliary_resources.h"
#include "tests/server_vector_search_execution_test.cpp"
static std::atomic<uint64_t> limit{UINT64_MAX}, attempts{}, peak{};
static bool Headroom(uint64_t amount) {
  ++attempts;
  peak.store(std::max(amount, peak.load()));
  return amount <= limit;
}
int main(int argc,char** argv) {
  if(int c=MaybeRunObjectWorker(argc,argv);c>=0)return c;
  if(int c=MaybeRunFileDocumentWorker(argc,argv);c>=0)return c;
  Fixture fixture;
  const auto budget = OptionalMemoryBudget::Service(Headroom);
  auto& objects = *fixture.objects;
  const auto first=fixture.id;
  std::string sample;
  for(int n=1;n<=10;++n) {
    if (n==6) fixture.id=NewSearchStore(fixture);
    std::string data;
    for(int j=0;j<280;++j) data += "alpha PLE SSD ";
    sample=fixture.Add(data,true,1024);
    if(n!=1 && n!=5 && n!=10)continue;
    for(auto cap:{UINT64_MAX, uint64_t{0},OptionalMemoryBudget::kMargin+(1U<<20)}) {
      for (auto kind:{"content","none","auto","both","filtered"}) {
        attempts=0;peak=0;limit=cap;
        Calls calls;VectorSearchUsage usage{};std::string k=kind;
        auto plan=MultiPlan();plan.ranker=(k=="auto"?"auto":"none");
        auto ids=std::vector<std::string>{fixture.id};
        if(k=="both"&&first!=fixture.id)ids.insert(ids.begin(),first);
        if(k=="filtered")plan.filters=Object({{"type",String("eq")},{"key",String("absent")},{"value",String("q")}});
        uint64_t held=0;
        auto cb=calls.callbacks;
        cb.embed=[&](const auto& in,auto* out){held=budget->Used();return calls.callbacks.embed(in,out);};
        auto r=k=="content"?VectorStores(objects).FileContent(Access(),fixture.id,sample):ExecuteVectorSearchPlan(objects,Access(),ids,plan,1024,cb,&usage);
        limit=UINT64_MAX;
        auto size=OutputJson(r.value).size();
        std::printf("%d %lu %s %d %s %lu %lu %lu %lu %d %d %zu\n",n,cap,kind,r.http_status,r.ok()?"ok":r.code.c_str(),attempts.load(),peak.load(),held,budget->Used(),calls.embeds,calls.reserves,size);std::fflush(stdout);
      }
    }
  }
}
