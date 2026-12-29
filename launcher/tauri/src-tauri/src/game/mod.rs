//! Build discovery, validation and ReXGlue 0.16.0 launch settings.

mod platform;
mod builds;
mod staged;
pub use staged::prefer_staged;
mod settings;
mod build_request;
mod args;
mod display;
mod saves;
mod profiles;
#[cfg(test)]
mod test_support;

pub use platform::*;
pub use builds::*;
pub use settings::*;
pub use build_request::*;
pub use args::*;
pub use display::*;
pub use saves::*;
pub use profiles::*;
