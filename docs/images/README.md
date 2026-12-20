# Integration screenshots

Captured on December 20, 2026 from the real Live Activities panel in a disposable local Home Assistant Core 2026.11.0 instance, using integration 0.8.12 from this repository. All four images show the desktop layout with Home Assistant's sidebar visible.

Captured with the `capture-flow` skill in headless Chrome at a **1600 × 1120 CSS pixel viewport and 2× device scale**. Each lossless PNG is **3200 × 2240 pixels**. The capture checks the selected activity, the preview content, the visible bin pictures in demo data, the designer's colour and artwork controls and the phone dialog before taking each screenshot. The only page errors were the expected 404s for `/local/waste/*.png`, which this test instance does not have; the preview then shows the bin pictures the integration ships. No definitions were saved and no test notifications or Live Activities were sent during capture.

| File | View |
| --- | --- |
| `activity-editor.png` | Washing machine layout blocks and rendered preview |
| `waste-collection.png` | Waste collection editor with colour swatches and the bin pictures in the demo preview |
| `visual-designer.png` | Optional visual designer: block library, layers, preview and the tile inspector with bin artwork and colours |
| `manage-phones.png` | Mock phone registration, notify action and provider test mode |

The four sample activities (washing machine, waste collection, 3D print and watering), their content and the Demo iPhone registration are mock data. Start conditions are false. Button mappings only set mock run values or end a mock activity. The provider uses fixture transport and never contacts Apple. No credentials, real phone identifiers or household URLs are included.

These are screenshots of the Home Assistant editor and its preview, not evidence of delivery or rendering on a physical iPhone.
