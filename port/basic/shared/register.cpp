#include "diablo3_pch.h"
#include <rex/kernel/function_dispatcher.h>

// Keep the SDK entry point, using the same ordered table as the runtime.
// shared_guest.py checks this against the generated registrar before linking.
void diablo3_RegisterFunctions(rex::kernel::IFunctionRegistrar* registrar) {
  for (const auto* entry = kPPCFuncMappings; entry->address != 0; ++entry) {
    registrar->SetFunction(static_cast<u32>(entry->address), entry->host);
  }
}
