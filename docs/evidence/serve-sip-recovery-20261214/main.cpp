#include "q4t/server/sip_webhook.h"
int SipOwnerFixture(int argc, char** argv);
int main(int argc, char** argv) {
  const int result = q4t::server::MaybeRunSipWebhookWorker(argc, argv);
  return result < 0 ? SipOwnerFixture(argc, argv) : result;
}
