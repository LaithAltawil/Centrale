fn main() {
    // tauri-build only puts the app manifest into binaries, so `cargo test` on Windows dies
    // with STATUS_ENTRYPOINT_NOT_FOUND. Embed the same manifest into every target instead.
    let windows = tauri_build::WindowsAttributes::new_without_app_manifest();
    tauri_build::try_build(tauri_build::Attributes::new().windows_attributes(windows))
        .expect("failed to run tauri-build");
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        println!("cargo:rerun-if-changed=windows-app.rc");
        println!("cargo:rerun-if-changed=windows-app.manifest");
        embed_resource::compile_for_everything("windows-app.rc", embed_resource::NONE)
            .manifest_required()
            .expect("failed to embed the Windows manifest");
    }
}
