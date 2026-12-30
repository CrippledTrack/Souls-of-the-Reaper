// Run with a disposable user root. No disc, window or GPU is required.
#include "codegen/tool_runtime.h"
#include "xam/profile_store.h"
#include <rex/kernel/title_runtime.h>
#include <rex/xam/content_manager.h>
#include <rex/xam/user_profile.h>
#include <cassert>
#include <iostream>

int main(int argc, char** argv) {
  assert(argc == 6);
  const std::filesystem::path root(argv[1]);
  rex::codegen::ToolApp app("profile-test", root);
  const bool with_title = std::filesystem::is_regular_file(root / "Default.xex");
  auto title = app.Open(root, with_title ? "Default.xex" : "");
  if (!title) {
    std::cerr << title.error().message << '\n';
    return 1;
  }
  auto& manager = title->GetRuntime().GetContentManager();
  rex::xam::UserProfile profile;
  auto id = profile.GetXUID();
  assert(std::format("{:016X}", id) == argv[2]);
  assert(profile.GetName() == argv[3]);
  if (with_title) assert(manager.ResolveGameUserContentPath().filename() == argv[2]);

  using rex::xam::MatchesSaveOwner;
  assert(MatchesSaveOwner(id, id) && MatchesSaveOwner(uint32_t(id), id));
  assert(MatchesSaveOwner(0, id) && MatchesSaveOwner(UINT64_MAX, id));
  assert(!MatchesSaveOwner(id + 1, id) && !MatchesSaveOwner(id ^ (1ull << 32), id));

  // Exercise the same registry and disk store the picker uses. Join out
  // of order, with colliding low halves and a signed-out slot.
  using namespace rex::xam;
  LocalPlayers players;
  auto connected = [](unsigned slot) { return slot < 4; };
  assert(players.JoiningSlot(connected) == 0);
  assert(players.SignIn(0, profile));
  assert(!players.SignIn(1, profile));
  assert(players.Owner(1) == 0 && players.Owner(0xFE) == id);
  players.NoteJoin(3);
  assert(players.JoiningSlot(connected) == 3);
  ProfileStore store(root / "picker" / argv[2] / argv[4] / argv[5]);
  std::string error;
  assert(!store.Create(players, "   ", error));
  assert(!store.Create(players, profile.GetName(), error));
  auto made = store.Create(players, "  Partner  ", error);
  assert(made && made->name == "Partner");
  assert(!store.Create(players, "partner", error));
  auto saved = store.List();
  assert(saved.size() == 1 && saved.front().id == made->id);
  UserProfile partner(made->id, made->name);
  assert(players.SignIn(3, partner));
  UserProfile collision(made->id ^ (1ull << 32), "Duplicate");
  assert(!players.SignIn(2, collision));
  assert(players.Owner(3) == made->id && players.Owner(0, made->id) == 0);
  assert(players.Owner(0xFE, uint32_t(made->id)) == made->id);
  assert(players.Owner(0xFF, made->id) == made->id);
  assert(players.Owner(0xFE, collision.GetXUID()) == 0);
  UserProfile two(0xB13EBABE00000002ULL, "Two"), three(0xB13EBABE00000003ULL, "Three");
  assert(players.SignIn(1, two) && players.SignIn(2, three));
  assert(players.Mask() == 15 && players.JoiningSlot(connected) == 4);
  assert(!players.SignIn(4, profile) && !players.Get(4));

  rex::kernel::XCONTENT_AGGREGATE_DATA save{};
  save.device_id = 1;
  save.content_type = rex::kernel::XContentType::kSavedGame;
  save.SetFileName("d3save");
  save.title_id = 0x394F07D4;
  save.xuid = id;
  auto license = std::stoul(argv[4]);
  if (std::string_view(argv[5]) == "create") {
    assert(!manager.HasContent(id, save));
    assert(manager.CreateContent("save", id, save));
    assert(manager.WriteContentHeaderFile(id, save, license));
    assert(manager.CloseContent("save"));
  }
  auto items = manager.ListContent(1, id, save.content_type, save.title_id);
  assert(items.size() == 1 && items.front().xuid == id);
  auto opened = manager.OpenContent("again", id, items.front());
  assert(opened && *opened == license);
  assert(manager.CloseContent("again"));
}
