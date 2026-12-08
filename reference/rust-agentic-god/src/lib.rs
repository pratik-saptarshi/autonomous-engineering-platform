//! Check-only Rust reference port of the host governance policy.
//!
//! The crate never executes a requested command and never writes to the host. It exists so
//! the admission, dispatch and routing rules can be tested as one dependency-free codebase.

pub mod admission;
pub mod config;
pub mod dispatch_policy;
pub mod json;
pub mod routing;
pub mod sha256;
pub mod unicode_tables;
