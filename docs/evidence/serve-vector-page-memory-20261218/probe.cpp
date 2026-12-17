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
bool Observe(uint64_t) { ++probes; return allow; }
BinaryAccess Access() {return {"client:alpha",std::chrono::steady_clock::now()+10s,{}};}
std::string ID(ObjectReply reply) {
  if (!reply.ok()) throw std::runtime_error(reply.code+" "+reply.message);
  return reply.value.GetString("id");
}
int main(int argc,char** argv) {
  if(int c=MaybeRunObjectWorker(argc,argv);c>=0)return c;
  if (argc!=2) return 2;
  ObjectStoreOptions opt; opt.directory=argv[1];
  ObjectStore objects(opt);
  VectorStores stores(objects);
  auto dense=Object(),ids=Array();
  for(int i=0;i<16;++i) Set(&dense,"k"+std::to_string(i),String(std::string(128,'a')));
  auto root=ID(stores.Create(Access(),Object()));
  for(int i=0;i<16;++i){
    FileUpload upload(objects,Access(),"multipart/form-data; boundary=f");
    auto r=upload.Feed("--f\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\nuser_data\r\n--f\r\nContent-Disposition: form-data; name=\"file\"; filename=\"MODEL.md\"\r\n\r\nProject document\r\n--f--\r\n",Access().deadline);
    if(!r.ok()) throw std::runtime_error(r.code);
    ids.array.push_back(String(ID(upload.Finish())));
    ID(stores.Create(Access(),Object({{"metadata",dense}})));
  }
  auto batch=ID(stores.CreateBatch(Access(),root,Object({{"file_ids",ids},{"attributes",dense}})));
  auto budget=OptionalMemoryBudget::Service(Observe);
  for(bool ok:{true,false})for(int n:{1,16})for(auto kind:{"collection","members","batch"}){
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
