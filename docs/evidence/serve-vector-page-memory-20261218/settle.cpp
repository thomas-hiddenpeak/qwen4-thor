#include "src/server/object_protocol.h"
#include "src/server/stored_read.h"
#include "q4t/server/vector_stores.h"
#include "q4t/server/files.h"
#include <chrono>
#include <cstdio>
#include <stdexcept>
using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;
static bool allow = true;
static unsigned probes = 0;
bool Observe(uint64_t bytes) { std::fprintf(stderr,"claim %lu\n",bytes); ++probes; return allow; }
BinaryAccess Access() {return {"client:alpha",std::chrono::steady_clock::now()+10s,{}};}
std::string ID(ObjectReply reply) {
  if (!reply.ok()) throw std::runtime_error(reply.code+" "+reply.message);
  return reply.value.GetString("id");
}
int main(int argc,char** argv) {
  if(int c=MaybeRunObjectWorker(argc,argv);c>=0)return c;
  if (argc!=4) return 2;
  ObjectStoreOptions opt; opt.directory=argv[1];
  ObjectStore objects(opt);
  VectorStores stores(objects);
  const std::string root=argv[2],batch=argv[3];
  auto files=stores.ListBatchFiles(Access(),root,batch,Object());
  if(!files.ok() || files.value.GetArray("data")->array.size()!=16) return 3;
  for(const auto& row : files.value.GetArray("data")->array){
    VectorIngestionClaim claim;
    if(!stores.Claim(Access(),root,row.GetString("id"),"fixture",60,&claim).ok()) return 4;
    if(!stores.Cancel(Access(),claim).ok()) return 5;
  }
  auto terminal=stores.RetrieveBatch(Access(),root,batch);
  if(!terminal.ok() || terminal.value.GetString("status")!="cancelled")return 6;
  auto budget=OptionalMemoryBudget::Service(Observe);
  for(bool ok:{true,false})for(int n:{1,2,14,15,16,17,20})for(auto kind:{"collection","members","batch"}){
    allow=ok;probes=0;
    ObjectRequest p;p.limit=n;
    auto q=Object({{"limit",Number(n)}});
    auto r=std::string(kind)=="collection"?stores.List(Access(),p):
         std::string(kind)=="members"?stores.ListFiles(Access(),root,q):
         stores.ListBatchFiles(Access(),root,batch,q);
    auto size=MeasureInputJson(r.value);
    std::printf("%s %d %d %d %s %u %zu %zu %zu\n",kind,ok,n,r.http_status,r.code.empty()?"ok":r.code.c_str(),probes,size.capacity,size.encoded,budget->Used());
  }
}
