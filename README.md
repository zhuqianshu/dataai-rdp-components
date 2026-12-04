# dataai-rdp-components

Prebuilt, relocatable FreeRDP client used by DataAi's RDP jump host feature.

Downloads are in [Releases](../../releases). Each archive has a `.sha256` file; verify it before use.

| Archive | Contents |
|---|---|
| `freerdp-<version>-rdp2tcp<patch>-darwin-arm64.tar.gz` | `sdl-freerdp` and its bundled dylibs (macOS arm64, ad-hoc signed) |

## About the build

- FreeRDP 3.17.2 (Apache-2.0, https://github.com/FreeRDP/FreeRDP) with one patch to the `rdp2tcp` channel: the copy thread starts after the channel opens, and the channel is registered with `CHANNEL_OPTION_SHOW_PROTOCOL`. The patch is `freerdp-rdp2tcp-connect-order.patch`, included in every archive.
- Bundled third-party libraries (from Homebrew builds): OpenSSL, FFmpeg (libavutil, libswscale), SDL2, SDL2_ttf, FreeType, libpng, json-c. Their own licenses apply to their files.
- The archive is ad-hoc signed, not notarized. Files downloaded by an app carry no quarantine flag; if you download in a browser, run `xattr -dr com.apple.quarantine freerdp` after extracting.
- Minimum macOS version is recorded in `manifest.json` (`min_macos`).
