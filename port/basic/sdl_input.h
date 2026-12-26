#pragma once

#include <atomic>
#include <rex/driver_context.h>
#include <rex/driver_module.h>
#include <rex/hid/input_driver.h>

namespace d3 {

// RexGlue 0.15 holds the input mutex across pad reads. SDL's synchronous
// SDL_PumpEvents call then waits for the UI, which needs the same mutex to
// release the input block when an XAM prompt closes.
class SdlInput final : public rex::hid::IInputDriver, private rex::IDriverContext {
 public:
  explicit SdlInput(std::unique_ptr<rex::IDriver> driver)
      : pad_(static_cast<rex::hid::IInputDriver*>(driver.release())) {}

  std::string_view GetName() const override { return pad_->GetName(); }

  rex::Result<void> Initialize(rex::IDriverContext& context) override {
    context_ = &context;
    REX_TRY_VOID(pad_->Initialize(*this));
    polling_ = true;
    return rex::Ok();
  }

  void Shutdown() override {
    polling_ = false;
    pad_->Shutdown();
  }

  u64 GetDeviceRevision() const override { return pad_->GetDeviceRevision(); }
  void EnumerateDevices(std::vector<rex::hid::PadDevice>& out) override {
    pad_->EnumerateDevices(out);
  }
  rex::Result<rex::hid::PadState> GetDeviceState(rex::hid::PadDeviceID id) override {
    return pad_->GetDeviceState(id);
  }
  rex::Result<rex::hid::PadCapabilities> GetDeviceCapabilities(rex::hid::PadDeviceID id) override {
    return pad_->GetDeviceCapabilities(id);
  }
  rex::Result<void> SetDeviceVibration(rex::hid::PadDeviceID id,
                                       const rex::hid::PadVibration& vibration) override {
    return pad_->SetDeviceVibration(id, vibration);
  }
  u16 TakeDevicePresses(rex::hid::PadDeviceID id) override { return pad_->TakeDevicePresses(id); }

 private:
  rex::ISettingsRegistry& GetSettingsRegistry() override { return context_->GetSettingsRegistry(); }
  rex::ILogger& GetLogger() override { return context_->GetLogger(); }
  void PostToUIThread(rex::MoveOnlyFunction<void()> fn) override {
    context_->PostToUIThread(std::move(fn));
  }

  rex::Result<void> RunOnUIThread(rex::MoveOnlyFunction<void()> fn) override {
    // Init and shutdown must finish synchronously. During polling the only
    // UI task in rexhid-sdl3 0.15.0 is a stateless pump. Read the latest
    // events from SDL's event watch and queue at most one more pump.
    if (!polling_) return context_->RunOnUIThread(std::move(fn));
    if (!pending_->exchange(true)) {
      PostToUIThread([pending = pending_, pump = std::move(fn)]() mutable {
        pump();
        pending->store(false);
      });
    }
    return rex::Ok();
  }

  std::unique_ptr<rex::hid::IInputDriver> pad_;
  rex::IDriverContext* context_ = nullptr;
  bool polling_ = false;
  std::shared_ptr<std::atomic<bool>> pending_ = std::make_shared<std::atomic<bool>>(false);
};

class SdlInputModule final : public rex::Module, public rex::IDriverModule {
 public:
  REX_MODULE_NAME("d3-input")
  REX_SERVES(::rex::IDriverModule)

  rex::Result<void> Connect(rex::IInterfaceFactory& factory) override {
    factory_ = &factory;
    return rex::Ok();
  }

  // Code modules precede rexhid. Wait until Init so the SDK selects and
  // loads its usual plugins before we wrap just the SDL input registration.
  rex::Result<void> Init() override {
    for (auto* module : factory_->FindAll<rex::IDriverModule>()) {
      for (const auto& driver : module->GetDrivers()) {
        if (driver.type == rex::DriverType::kInput && driver.name == "sdl3") {
          create_ = driver.create;
          return rex::Ok();
        }
      }
    }
    return rex::Ok();
  }

  void Disconnect() override {
    create_ = nullptr;
    factory_ = nullptr;
  }

  std::span<const rex::DriverRegistration> GetDrivers() const override {
    static constexpr rex::DriverRegistration registration{
        rex::DriverType::kInput, "sdl3", {}, []() -> std::unique_ptr<rex::IDriver> {
          return std::make_unique<SdlInput>(create_());
        }};
    return {&registration, create_ ? 1u : 0u};
  }

 private:
  rex::IInterfaceFactory* factory_ = nullptr;
  inline static decltype(rex::DriverRegistration::create) create_ = nullptr;
};

}  // namespace d3
