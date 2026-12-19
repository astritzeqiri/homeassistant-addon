# Images in Live Activities

Tiles accept an `image` path alongside their title and fallback SF Symbol:

```yaml
type: tiles
items:
  - title: Bio waste
    symbol: leaf.fill
    image: /local/waste/bio.png
  - title: Other waste
    symbol: trash.fill
    image: /local/waste/other-waste.png
  - title: Paper
    symbol: newspaper.fill
    image: /local/waste/paper.png
  - title: Mixed packaging
    symbol: shippingbox.fill
    image: /local/waste/packaging.png
```

The image can also be an absolute HTTPS URL, such as
`https://ha.example/local/waste/bio.png`. The phone downloads only from an
already signed-in, verified address of the Home Assistant installation that
owns the activity. Prefer `/local/…` paths when using both home and remote
addresses: they work through either verified connection. PNG, JPEG and WebP
are supported. URL credentials, query strings, fragments, redirects and paths
outside `/local/` are rejected.

The push carries the path, never the image bytes. When the app registers or
refreshes the server's activity list, it caches referenced images from the
definitions and latest rendered content. Literal calendar entries accept
`image` too, and pass it to `events[].tile`. The waste collection preset fills
in the four paths above. For an existing definition, add those paths to its
tile items or calendar entries in the Live Activities editor; this is not an
automatic rewrite of existing household configuration.

The app and widget use an installation-scoped App Group cache. Downloads use
the existing Home Assistant session. Accepted source files are limited to 2 MB, then decoded and
downsampled to at most 132 pixels (44 points at 3×). The cache holds at most
64 images per installation and refreshes files older than 24 hours when the
app next syncs. Forgetting the server removes its cache. No credentials or raw
server addresses are stored in cache filenames.

A Live Activity cannot fetch an image URL by itself. A new arbitrary path
therefore needs an app sync before it can appear in a remote start. Cached
images remain available offline; a missing image uses the supplied symbol.
The app additionally bundles presentation-sized copies of the four dashboard
bin images above, so those bins render even before the first sync. Replacing
dashboard artwork is picked up on a later app sync without another build.
[Apple's network constraints and shared-container guidance](https://developer.apple.com/documentation/widgetkit/developing-a-widgetkit-strategy).

Layout capability 3 adds optional images while retaining the version-2 content
format. Layout-2 apps stay eligible and ignore `image`, drawing the symbol and
title. The updated app is required to show images.

Before a future signed build, enable the App Group specified by
`HA_IMAGE_APP_GROUP` in `project.yml` for both the app and widget App IDs and
refresh their signing profiles. The entitlement and Info.plist settings are
included in the generated project. Local fixture and simulator checks do not
verify production provisioning or delivery. TestFlight uploads require an explicit release request.
