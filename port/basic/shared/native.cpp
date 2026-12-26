#include "diablo3_init.h"
#include "native_tables.h"
#include <rex/kernel/function_dispatcher.h>

extern const PPCFuncMapping base_kPPCFuncMappings[];
extern const PPCFuncMapping update_kPPCFuncMappings[];
rex::kernel::RecompiledModule& base_GetRecompiledModule();
rex::kernel::RecompiledModule& update_GetRecompiledModule();

const NativeTables* d3_guest = nullptr;

namespace {
using rex::kernel::RecompiledModule;
using rex::kernel::TitleRuntime;

// TitleApp selects exactly one image by section digest. Bind before any
// guest thread starts and release only after the last thread has stopped.
class SharedModule final : public RecompiledModule {
 public:
  SharedModule(const RecompiledModule& module, const NativeTables& tables)
      : RecompiledModule(module.GetName(), module.GetImage()), tables_(tables) {}

  rex::Result<void> AttachTitle(TitleRuntime& title) override {
    REX_TRY_VOID(RecompiledModule::AttachTitle(title));
    d3_guest = &tables_;
    return rex::Ok();
  }

  void DetachTitle(TitleRuntime& title) override {
    RecompiledModule::DetachTitle(title);
    d3_guest = nullptr;
  }

 private:
  const NativeTables& tables_;
};

void Register(rex::kernel::IFunctionRegistrar* registrar, const PPCFuncMapping* entry) {
  for (; entry->address; ++entry)
    registrar->SetFunction(static_cast<u32>(entry->address), entry->host);
}
}  // namespace

std::span<RecompiledModule* const> GetRecompiledModules() {
  static SharedModule base(base_GetRecompiledModule(), base_tables);
  static SharedModule update(update_GetRecompiledModule(), update_tables);
  static RecompiledModule* const modules[] = {&base, &update};
  return modules;
}

void diablo3_base_RegisterFunctions(rex::kernel::IFunctionRegistrar* registrar) {
  Register(registrar, base_kPPCFuncMappings);
}

void diablo3_update_RegisterFunctions(rex::kernel::IFunctionRegistrar* registrar) {
  Register(registrar, update_kPPCFuncMappings);
}
