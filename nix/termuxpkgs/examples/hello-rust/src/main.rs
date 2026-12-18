cfg_if::cfg_if! {
    if #[cfg(any(target_os = "android", target_os = "linux"))] {
        fn platform() -> &'static str {
            "android/bionic"
        }
    } else {
        fn platform() -> &'static str {
            "other"
        }
    }
}

fn main() {
    println!(
        "termuxpkgs-rust-ok ({} {})",
        env!("CARGO_PKG_NAME"),
        platform()
    );
}
