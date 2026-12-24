# Designing activities in Home Assistant

Every Live Activity is designed in Home Assistant. The iPhone app knows nothing about washers, bins or printers: it draws a list of blocks (a header, progress, a timer, rows, tiles, buttons and a few more) and sends button presses back. A new activity, or a change to one, needs no app release.

Tiles can carry [image paths](activity-images.md), including the waste dashboard’s bin artwork. Layout-3 apps display cached images; earlier layout-2 apps retain the symbol and title fallback.

Design activities in the **Live Activities** dashboard or in `configuration.yaml`. Both use the same format.

## Dashboard

If you accidentally swipe away a Live Activity, open the iOS app, open its connected Home Assistant server, and select **Show again** next to the activity under **Remote Live Activities**. **Refresh activities** reloads the list. This needs the app and integration versions that support restoration, a reachable server, Live Activities permission, and a working push provider. Ordinary notification history is not restored.

Restoration applies only to this phone. Home Assistant checks that the definition is enabled, still targets it, has a currently true condition and has not been ended by an activity button. It uses freshly rendered content, keeps the original expiry time and run variables, and creates a new lifecycle so late reports from the dismissed one cannot close its replacement. Automatic template updates continue to respect dismissal until you explicitly restore. The app checks whether the activity is already present before requesting a replacement; a start still in transit can remain uncertain, and device delivery needs signed-iPhone verification. [ActivityKit lifecycle](https://developer.apple.com/documentation/activitykit/displaying-live-data-with-live-activities)

Sign in to Home Assistant as an administrator and open **Live Activities** in the sidebar. The integration adds this panel when it loads. [Home Assistant custom panels](https://contributors.home-assistant.io/frontend/custom-ui/panel/)

1. Choose **New activity** and pick a starting point: a blank activity, an entity state (such as a washer that is running), a waste collection from calendars, a 3D print or watering. Fill in its entities. The preset builds a full definition that you can then change freely.
2. Under **Layout**, add, move and remove blocks, and fill in their fields. Select an `@entity` suggestion to use an entity's state, or enter a Home Assistant template. A list of rows, tiles or buttons can also be one template that renders the list.
3. Under **Buttons**, give each button an action to run, values to remember, and whether it ends the activity.
4. Under **Dynamic Island**, choose what the compact and minimal views show. Without a choice they show the header symbol and the first timer, progress or status.
5. Choose the phones, the timing and, for calendar-based activities, the calendars. Under **Alerts**, choose which changes should light up the phone while the activity runs.
6. Select **Render preview** to see the blocks with current entity values, and any warnings. The preview sends no push.
7. After saving, select **Show on my phone** to put the activity on its phones for two minutes with its current content, whatever its condition says. The test uses its own run, so the activity's real run is not touched, and its buttons do nothing during the test. In test mode the provider records it and nothing reaches the phone.

New definitions start disabled. Enabling and saving one whose condition already matches starts it at once. The **Advanced** section shows the whole definition as JSON, which you can edit or paste. Edits are saved in Home Assistant storage and applied without a restart. Disable an activity to end its current run, or delete it to remove it. YAML activities can be viewed and previewed here; edit those in `configuration.yaml` and use **Reload activities**. Each ID must be unique across both sources.

### Optional visual designer

The standard editor stays the default. Open **Advanced customization → Open designer** for a larger canvas with a block library, ordered layers and a settings inspector. Click a block to add it, drag blocks into the layer list or reorder existing layers. Up/down buttons provide the same ordering controls without dragging. Select a layer or a rendered block on the phone to edit its existing text, `@entity` bindings, templates, appearance and visibility conditions. The **Activity** tab keeps the existing run conditions, recipients, actions, calendars and Dynamic Island settings available. The height meter and overflow warnings use the same presentation budget as the standard preview.

Both editors operate on the same draft definition. **Back to editor** and Escape keep edits without saving; **Save** uses the existing integration validation and save path. There is no separate designer schema or generated code. **JSON** exposes the whole definition, including templates and button actions. **Download JSON** exports the current applied draft. **Import file** stages a JSON file for review; **Apply JSON** loads it into both editors. Unapplied JSON edits prevent saving, testing or downloading a different definition. Importing into an existing activity retains that activity's ID; a new draft can use the imported ID.

**Undo** and **Redo**, in both editors, step through unsaved draft edits; ⌘/Ctrl Z and ⌘/Ctrl Shift Z (or Ctrl Y) do the same while the editor has focus. Typing in one field counts as one step. They never undo a save, a test or anything already sent to Home Assistant, and opening another activity starts a new history. Colour fields offer the named colours as swatches, a Default swatch that removes the colour, a system colour picker for any other `#RRGGBB`, and a **Custom value or template** field for an `@entity` binding or Jinja. New blocks and items start with sample values that pass validation, and each new button gets an unused ID (`button`, `button_2`, …).

Tiles and calendars can pick the waste bin artwork the iOS app bundles (bio waste, other waste, paper, mixed packaging). Picking one stores the usual `/local/waste/…png` path, so phones keep loading it from your Home Assistant. When that file is not in your `www/waste/` folder, the dashboard preview falls back to the copy the integration ships, so the preview still shows the bin. Demo data also chooses matching artwork for tiles whose label names a bin type. Saved activities are never rewritten.

The [vacuum designer example](examples/designer-vacuum.json) is an importable definition using placeholder entities and starts disabled. Replace its entities and choose recipients before saving. Full-layout templates remain templates; the designer does not flatten them into sample blocks. Use JSON or Activity settings to edit those. Conditional blocks can be absent from the live canvas and are still selectable in the layer list. YAML-defined activities remain read only, including in the designer, and can be downloaded as JSON. Canvas source indexes are preview metadata and never enter the stored definition or ActivityKit payload. Absolute positioning, arbitrary HTML and new block types are outside the compiled native renderer.

**Visual conditions.** Under **When it runs**, use **Add condition** to choose an entity state, a numeric threshold, a template expression or a nested condition group. Groups match **All conditions (AND)** or **Any condition (OR)**. Numeric checks reject unavailable and non-numeric states. Individual conditions collapse to readable summaries. The same builder appears under **Show only when…** on blocks and individual rows, tiles and buttons; an empty visibility group means always shown. Incomplete conditions must be completed or removed before saving. These controls generate the existing Jinja format, shown under **Generated template**. Existing state comparisons and state lists open visually; expressions retain a template condition, while Jinja statements and whitespace-control templates stay in **Template** mode without being replaced.

**Button actions.** Each button has a collapsible action card with a Home Assistant action picker, target entity suggestions (comma-separated for multiple targets), typed action-data fields, remembered values and an end-activity switch. Field suggestions come from the selected HA action's definition when available. Remembered values support text, numbers and booleans; action data also supports nested JSON. **Advanced: edit data as JSON** remains available. Changing editor controls preserves existing values and invalid JSON text remains visible until corrected. These edits do not execute actions; saving an enabled definition can affect its automatic run as described above.

A successful non-ending button response can include the freshly rendered `view`, after its Home Assistant action and remembered values have changed. Supporting app builds display that confirmed result directly, clearing the busy mark without waiting for the follow-up push. A different card received while the request was in flight is preserved. Earlier app/integration combinations continue to use pushes. Changes made independently from a Home Assistant dashboard still follow the activity's update interval.

## Example

```yaml
home_live_activities:
  activities:
    - id: washer
      name: Washing machine
      active: "{{ is_state('sensor.washer_state', 'running') }}"
      accent: teal
      url: /lovelace/laundry
      blocks:
        - type: header
          symbol: washer.fill
          title: Washing machine
          subtitle: "{{ state_attr('sensor.washer_state', 'program') }}"
          status: "{{ 'Paused' if run.get('paused') else 'Washing' }}"
        - type: progress
          value: "{{ states('sensor.washer_progress') }}"
        - type: columns
          items:
            - type: timer
              label: Done in
              end: "{{ states('sensor.washer_end_time') }}"
            - type: rows
              items:
                - {symbol: tornado, label: Spin, value: "{{ states('sensor.washer_spin') }} rpm"}
        - type: buttons
          items:
            - {id: pause, label: Pause, symbol: pause.fill, visible: "{{ not run.get('paused') }}"}
            - {id: stop, label: Stop, symbol: stop.fill, style: destructive}
      compact:
        trailing:
          progress: "{{ states('sensor.washer_progress') }}"
      actions:
        pause:
          action: script.washer_pause
          set: {paused: true}
        stop:
          action: script.washer_stop
          end: true
      dismissal: default

    - id: bins
      name: Bins out tonight
      active: "{{ now().hour >= 15 and events | selectattr('days', 'eq', 1) | list | count > 0 }}"
      calendars:
        - {entity_id: calendar.bio_waste, label: Bio waste, detail: Brown bin, symbol: leaf.fill, color: brown}
        - {entity_id: calendar.paper, label: Paper, detail: Blue bin, symbol: newspaper.fill, color: blue}
      calendar_days: 2
      blocks:
        - {type: header, symbol: trash.fill, title: Bins out tonight}
        - type: tiles
          items: "{{ events | selectattr('days', 'eq', 1) | map(attribute='tile') | list }}"
        - type: buttons
          visible: "{{ not run.get('done') }}"
          items: [{id: done, label: Bins are out, symbol: checkmark, style: prominent}]
      actions:
        done: {set: {done: true}, end: true}
```

After editing, call **Home Live Activities: Reload activities** (`home_live_activities.reload`). **List activities** (`home_live_activities.list_activities`) shows each activity's state, what it sent to each phone, warnings, and the registered phones with their device IDs. Both are admin actions.

## Create and edit through actions

Administrators can use these actions from scripts, Developer Tools, or authenticated service API clients:

- `home_live_activities.list_activities` returns each activity's full normalized `definition` and `source` (`dashboard` or `yaml`), alongside its existing status and registered phones. It requires a response.
- `home_live_activities.preview_activity` accepts a full `definition` and requires a response. It returns `active`, rendered `content`, `warnings` and `variables` using current Home Assistant values. It neither saves nor sends pushes or runs button actions.
- `home_live_activities.save_activity` accepts `activity_id`, `expected` and `definition`. All three fields must be present. To create, use `expected: null`. To edit, use the exact previous `definition` returned by `list_activities` as `expected`. To delete, use that previous definition and `definition: null`. A stale previous definition fails with `conflict`; read again before applying your changes. The optional response contains `activity_id` and the saved normalized `definition` (or null after deletion).

For example, create a disabled activity without sending anything:

```yaml
action: home_live_activities.save_activity
data:
  activity_id: laundry
  expected: null
  definition:
    id: laundry
    name: Laundry
    enabled: false
    active: "{{ is_state('sensor.washer_state', 'running') }}"
    blocks:
      - type: header
        symbol: washer.fill
        title: Laundry
response_variable: saved_activity
```

Saves use the dashboard's validation, template checks, storage and runner lifecycle. They appear in the dashboard and remain editable there after restart. YAML activities are read-only through these actions. Saving an enabled definition can immediately start or update an activity when its condition matches; disabling or deleting it ends its run. Preview first when you only want to inspect a proposed definition.

These actions become available after installing the integration update and restarting Home Assistant. Later definition edits apply immediately without another restart. Service response clients should request a response (for REST, append `?return_response` to `/api/services/home_live_activities/<action>`). See [Home Assistant action responses](https://contributors.home-assistant.io/core/integrations/actions/#return-response-data).

## Phones and notifications

The **Live Activities** dashboard lists every registered phone. You can rename a phone there; scripts can then address it by that name. **Send test** delivers a short notification so you can see that the phone receives it.

Call **Home Live Activities: Send notification** (`home_live_activities.send_notification`) from a script or automation:

```yaml
action: home_live_activities.send_notification
data:
  device_id: Kitchen iPhone
  title: Washing machine
  message: Ready to unload
  url: /lovelace/laundry
  tag: washer-done
```

`device_id` can be a phone name, a device ID, a list of either, or `all`. Optional fields are `subtitle`, `sound`, `interruption_level` (`active`, `passive` or `time_sensitive`), `group`, `tag`, `url`, `image` and `actions`. A path in `url` opens on the Home Assistant that sent the notification. The phone must allow notifications in iOS and have reported its notification token. The action returns each phone's result. APNs acceptance is not proof that the phone displayed the notification.

### Pictures, buttons and time-sensitive notifications

```yaml
action: home_live_activities.send_notification
data:
  device_id: Kitchen iPhone
  title: Front door
  message: Someone is at the door
  interruption_level: time_sensitive
  image: /api/camera_proxy/camera.front_door
  actions:
    - action: UNLOCK_DOOR
      title: Unlock
      icon: sfsymbols:lock.open
    - action: IGNORE
      title: Ignore
      destructive: true
```

- **Time-sensitive** notifications break through Focus and the notification summary, unless the person turned that off for the app in iOS.
- **`image`** is a picture on this Home Assistant (`/local/…`, `/media/local/…`, `/api/camera_proxy/…`, `/api/image_proxy/…`) or an `https://` address. Home Assistant signs addresses that need a sign-in for 15 minutes. The phone downloads the picture itself, so it must reach Home Assistant at that moment. If it cannot, the notification arrives without the picture.
- **`actions`** lists up to four buttons in the Companion app's format. A press fires `home_live_activities_action` with `action`, `tag` and `device_id`, and only for a button that notification had. Buttons work in each phone's last 20 notifications with buttons, however old they are, and need an unlocked iPhone. If Home Assistant cannot be reached, a second notification says that the button did not work. `REPLY` is not supported.

These need push provider 0.5.0 and an app build with the notification extension. An older provider sends the plain notification, and the result lists what was left out.

## Live Activities from an action

You can send a Live Activity from a script or automation without defining it on the dashboard. This works the same way as the Home Assistant Companion app's Live Activities: `send_notification` with `live_update: true` and a `tag` starts one. Sending again with the same tag updates it, and `message: clear_notification` with the tag ends it. The fields can sit in a nested `data:` mapping, so a Companion app `notify.mobile_app_*` payload can be pasted as is. Only the action name and `device_id` change. [Companion app Live Activities](https://companion.home-assistant.io/docs/notifications/live-activities)

### Drop-in for the Companion app's notify actions

Each phone also gets `notify.live_activities_<phone>`, named from the phone the way the Companion app names `notify.mobile_app_<phone>`. An automation that calls `notify.mobile_app_kitchen_iphone` works unchanged after renaming the action to `notify.live_activities_kitchen_iphone`. It keeps the same `message`, `title` and `data`. With `live_update: true` or `clear_notification` it starts, updates or ends a Live Activity. Anything else is an ordinary notification, using `subtitle`, `group`, `tag`, `url`, `image`, `actions`, `push.sound: none` and `push.interruption-level` (`passive` or `time-sensitive`; `critical` is sent as time-sensitive). Other notification fields are dropped. `notify.live_activities` sends to every phone. The actions follow the phones: renaming a phone on the dashboard renames its action. Two phones with the same name get `_2`, `_3`. The dashboard's **Manage phones** list shows each phone's action, and **Test Live Activity** sends a two-minute test that uses these fields.

```yaml
action: notify.live_activities_kitchen_iphone   # was notify.mobile_app_kitchen_iphone
data:
  title: Washing Machine
  message: Cycle started
  data:
    tag: washer_cycle
    live_update: true
    progress: 900
    progress_max: 3600
    notification_icon: mdi:washing-machine
    # Extras the Companion app does not have:
    subtitle: Utility room
    rows:
      Program: Cotton 40°
      Spin: "1200"
    actions:
      - action: PAUSE_WASHER
        title: Pause
        icon: sfsymbols:pause.fill
```

```yaml
action: home_live_activities.send_notification
data:
  device_id: Kitchen iPhone
  title: Washing Machine
  message: Cycle started
  data:
    tag: washer_cycle
    live_update: true
    progress: 900
    progress_max: 3600
    chronometer: true
    when: 2700
    when_relative: true
    notification_icon: mdi:washing-machine
    notification_icon_color: "#2196F3"
```

```yaml
action: home_live_activities.send_notification
data:
  device_id: Kitchen iPhone
  message: clear_notification
  data:
    tag: washer_cycle
```

| Field | Shown as |
| --- | --- |
| `title` | The header title. An update without a title keeps the current one. |
| `message` | A line of text under the header. |
| `critical_text` | The header status, top right. Without progress or a timer, it also appears in the Dynamic Island. |
| `progress`, `progress_max` | A progress bar with its percentage, also shown in the Dynamic Island. |
| `chronometer`, `when`, `when_relative` | A timer that counts down to `when`, or counts up from it if it has passed. `when` is a Unix time, or seconds from now with `when_relative`. The timer runs on the phone. |
| `notification_icon` | The header symbol. Common `mdi:` icons map to the closest SF Symbol. Others show a house. An SF Symbol name such as `washer.fill` is also accepted. |
| `notification_icon_color`, `color` | The icon and accent colour: `#RRGGBB`, `#RGB` or a colour name. |
| `progress_bar_color` | The bar colour. Defaults to the icon colour. |
| `url` | Opened when the activity is tapped. |
| `subtitle` | The header subtitle. Not in the Companion app. |
| `rows` | Up to 6 label and value lines: a mapping of label to value, or a list of `label`, `value`, `icon`, `color`. Not in the Companion app. |
| `actions` | Up to 3 buttons in the Companion app's actionable notification format: `action`, `title`, and optionally `icon` (`mdi:` or `sfsymbols:`) and `destructive: true`. `REPLY` is not supported. A press fires `home_live_activities_action` with `action` as written, `tag` and `device_id`. Use that event as the automation trigger in place of `mobile_app_notification_action`. |
| `blocks` | Any [layout blocks](#blocks) except `buttons`, added after the generated ones. An activity shows at most 8 blocks in all. Not in the Companion app. |

Each send replaces what the activity shows, apart from the kept title. Other Companion app and Android fields are accepted but have no effect, and the result lists them under `ignored`. They include `background_color`, `text_color`, `progress_bar_direction`, `relevance_score`, `silent`, `alert_once` and `sticky`. Updates already go out at low priority, as `silent` does in the Companion app. The result gives each phone's action (`start`, `update` or `end`) and its delivery status. `clear_notification` for a tag with nothing running reports `not_running` and sends nothing.

A phone that cannot show Live Activities is skipped. Its start is not kept for later. This happens when Live Activities are off or the app is too old. A start that waits for the phone's push-to-start token is kept until the token arrives, and is not counted as sent. Activities started this way are not listed on the dashboard, and their buttons only fire the event. **Show again** in the app cannot restore them. Apple's 8-hour limit and push budget still apply. The ID `live_update` is reserved for these activities.

The iPhone app asks for notification permission and uploads its device token after registration. Older app builds show **App update needed** until they are updated.

## Activity fields

| Field | Default | Meaning |
| --- | --- | --- |
| `id` | required | Lowercase identifier, up to 32 characters. Part of each activity key and sent to the phone as its template name. |
| `name` | `id` | Shown in the app's server screen and the dashboard. |
| `enabled` | `true` | `false` ends a running activity and starts nothing. |
| `devices` | `all` | `all` means every registered phone whose app can draw layout version 2. Or a list of device IDs from `list_activities`. |
| `active` | required | While it renders true (`true`, `on`, `yes`, a non-zero number), the activity runs. |
| `accent` | `blue` | The default colour of symbols, progress and buttons. |
| `url` | none | Opened when the activity is tapped: a path on this Home Assistant such as `/lovelace/laundry`, or an `https://` or `homeassistant://` link. |
| `blocks` | required | Up to 8 blocks, top to bottom. |
| `compact` | none | The Dynamic Island's `leading`, `trailing` and `minimal` glances. |
| `actions` | none | What each button does, by button ID. |
| `calendars`, `calendar_days` | none, `7` | Up to 12 calendars read into the `events` variable, looking 1 to 31 days ahead. |
| `max_hours` | `8` | 0.25 to 8. Apple ends Live Activities after eight hours. |
| `restart_at_limit` | `false` | `true` replaces the activity with a new one at `max_hours` while `active` is still true. See [long activities](#activities-longer-than-eight-hours). |
| `stale_minutes` | `60` | 15 to 480. The phone marks the activity as out of date when it has heard nothing for this long. |
| `alerts` | none | Up to 4 changes that light up the phone. See [alerts](#alerts). |
| `fallback_notification` | `false` | `true` sends an ordinary notification when the phone does not confirm the start within three minutes. |
| `min_update_seconds` | `30` | 10 to 3600. Changes inside this interval are held and sent together when it passes. A button press is shown at once. |
| `dismissal` | `immediate` | `default` leaves the final state on the Lock Screen for up to four hours. |

## Alerts

Updates are silent. An alert makes one of them light up the phone and play a sound:

```yaml
alerts:
  - when: "{{ is_state('sensor.printer_status', 'paused') }}"
    title: Print paused
    message: "{{ states('sensor.printer_error') }}"
    sound: true
```

An alert is sent when `when` turns from false to true during a run, not when it is already true at the start. The same alert waits at least five minutes before it repeats. It ignores `min_update_seconds`. A change that also ends the activity, or a phone whose activity cannot be updated yet, gets an ordinary notification instead. A phone that dismissed the activity gets none. Alerts count toward the update budget that iOS gives each activity, so keep them for changes that need attention.

## Activities longer than eight hours

With `restart_at_limit: true`, a new activity replaces the old one at the limit. It keeps the values that buttons remembered. Apple requires an alert to start an activity, so the phone alerts again at each restart. Without it, the activity ends at the limit and stays ended until the next run.

## Blocks

Every value can be a Home Assistant template, rendered again whenever an entity it reads changes. Any block or item can also have `visible`, a template that hides it while it renders false; the phone never sees it.

| Block | Fields |
| --- | --- |
| `header` | `symbol`, `title` (60), `subtitle` (80), `status` (24, at the top right), `color` |
| `text` | `text` (160), `style` (`title`, `headline`, `body`, `caption`), `color`, `align` (`leading`, `center`, `trailing`) |
| `progress` | `value` as a percentage from 0 to 100, `label`, `text` (shown instead of the percentage), `color`, `style` (`bar`, `ring`) |
| `timer` | `end`, `start`, `up` (count up instead of down), `label`, `color`. The timer ticks on the phone, so it needs no pushes. Times can be ISO, a Unix timestamp, or a local time without offset. |
| `rows` | `items`: up to 6 of `label`, `value` (40 each), `symbol`, `color` |
| `tiles` | `items`: up to 4 of `title`, `subtitle`, `symbol`, `color` |
| `buttons` | `items`: up to 3 of `id`, `label`, `symbol`, `color`, `style` (`normal`, `prominent`, `destructive`) |
| `columns` | `items`: up to 3 `header`, `text`, `progress`, `timer` or `rows` blocks side by side |
| `divider` | none |

A glance under `compact` has one of `symbol`, `text` (12), `progress` or `timer`, and an optional `color`.

Colours are `blue`, `teal`, `green`, `yellow`, `orange`, `red`, `pink`, `purple`, `indigo`, `gray`, `brown`, `black`, `white`, `primary`, `secondary` or `#RRGGBB`. Named colours are tuned for contrast in light and dark mode. Symbols are [SF Symbol](https://developer.apple.com/sf-symbols/) names; one the phone does not have is replaced by a generic symbol.

## Template variables

For a single calendar containing multiple waste types, use the [combined waste calendar example](examples/combined-waste-calendar.json). Replace `calendar.waste_collection` and select your phones before saving. It matches English/Slovenian event names to the bundled bin pictures, including collections with two waste types. Register the calendar once; assigning it four different labels repeats every event under all four names. The example previews the next future collection (up to 31 days ahead), while automatic reminders and acknowledgement remain limited to the evening before pickup. An unrecognized event uses its own title and a trash symbol. Collection-day events are excluded.

- `run`: values that buttons remembered during this run, through `set`. Empty when a run starts.
- `events`: upcoming events from `calendars`. Each has `label`, `detail`, `symbol` and `color` from its calendar, `summary`, `date`, `days` (0 today, 1 tomorrow), `all_day`, `start`, `time`, and ready-made `tile` and `row` items.

## Buttons

When a button is tapped on the Lock Screen, the phone sends only which button it was. Home Assistant then, in order:

1. calls `action` with `data` as the phone's owner, if the button has one, and waits up to 15 seconds;
2. stores the values in `set` (up to 16) in `run`;
3. ends the activity if `end` is true, or sends the new content at once.

A press is run once even if the phone retries it. The phone shows a spinner on the button meanwhile, and a short message if Home Assistant cannot be reached or the action fails. Only the person who registered the phone can press its buttons, and only a button its current content shows.

## How it behaves

- **Runs.** Each period in which `active` is true is one run, with the key `custom:<id>:<UTC start>`. When `active` turns false, the activity ends with the content rendered at that moment, so a final "Done" state can stay on screen. The next run starts a new activity.
- **Ended early.** An activity ended by a button, dismissed on the phone, or one that reached `max_hours` without `restart_at_limit` stays ended until the next run.
- **Out of date.** Home Assistant repeats unchanged content after half of `stale_minutes`, so a quiet activity stays current. If Home Assistant or the provider stops, the phone marks the card as out of date. The same happens on a phone whose app never reported its update token, for example because it could not reach Home Assistant after the start.
- **Bad values.** A template that fails or renders `unknown`, `unavailable` or an invalid value drops only that field, item or block, and `list_activities` and the preview list it as a warning. If nothing is left, the activity shows a header with its name. Content that would exceed Apple's 4 KB limit loses its last blocks. An `active` template that cannot be rendered leaves a running activity as it is and starts nothing.
- **Startup.** Templates are tracked only once Home Assistant has started, so entities that are still unavailable during startup cannot end a running activity. Each run is stored, so a restart continues the same activity.
- **Pushes.** Unchanged content sends nothing, apart from the repeat above. A timer end that moves by less than 30 seconds is not a change. Starts and ends are sent at once. Updates are spaced by `min_update_seconds` and use APNs priority 5.
- **Invalid configuration.** A reload with an error changes nothing: the loaded activities keep running, and the action names the activity and field to fix.
- **Older apps.** The app reports the layout version it can draw when it registers. A phone with an older build is left out of `all`. Listed by ID, it shows `not_supported_by_app` until the app is updated, and the activity starts then.
- **Earlier waste reminders.** A waste reminder configured with an earlier version becomes a `waste` dashboard activity, built from the waste collection preset with the same calendars, times and phone. Edit it like any other.

## What needs an app release

The blocks are drawn by code compiled into the widget extension, and Apple does not let it load new UI or code. Only these need an app update:

- a new kind of block, such as a chart, or a new field on a block;
- images anywhere other than on tiles. Tiles can show [images from Home Assistant](activity-images.md); Live Activities cannot load network images themselves.

A new block raises `ActivityView.layoutVersion` in the app and `LAYOUT_VERSION` in [`core/view.py`](../custom_components/home_live_activities/core/view.py). The app ignores fields and skips blocks it does not know, so a newer integration cannot break an older app.

## Apple Watch and CarPlay

On iOS 18 and later, a paired Apple Watch and CarPlay show a small card made from the same blocks: the header symbol and title, one line of status, and the first progress or timer. Nothing needs to be set up. Buttons are not shown there. Choose **Apple Watch and CarPlay** as the preview surface to see it.

## Home Assistant entities

The integration adds entities you can use in automations and on dashboards:

- **Push provider** (connectivity): off when the provider does not answer. It is checked every five minutes, and a repair issue appears after two failures in a row.
- One sensor for each activity, on while it runs.
- For each phone, **Ready for activities**, with the `reason` when it is not, and **Last contact**.

Deleting a Home Assistant user also removes their phones and ends the activities on them. Deactivating a user does not.

## Test a print with the app in the background

In an approved Home Assistant test instance, create a **3D print** activity from its preset. Choose the printer's status and progress entities, and set **Phones** to the TestFlight iPhone. Configure the provider for production APNs, then sign in once on the TestFlight iPhone and confirm registration in the server's Live Activities section. Return to the Home Screen, lock the iPhone, and use an approved test print or test entities to trigger the transition into `printing`. Check that the activity appears, updates as progress changes, that its buttons run the chosen scripts, and that it ends when the printer leaves `printing`. Repeat separately after swiping the app away from the app switcher. Record what the phone displays and the provider result. [Remote delivery setup](remote-live-activities.md)

## Tests

- `python3 -m unittest discover -s Tests/homeassistant` includes [`test_custom_activities.py`](../Tests/homeassistant/test_custom_activities.py), which covers definitions, rendering fallbacks, calendars, buttons, throttling, runs, presets and older apps.
- [`run_custom_smoke.py`](../Tests/homeassistant/run_custom_smoke.py) runs a YAML activity with buttons and a dashboard activity through HA Core, the integration and the fixture provider in a network-disabled container. Its docstring has the command.
- [`run_reliability_smoke.py`](../Tests/homeassistant/run_reliability_smoke.py) checks the entities, alerts, notification buttons and pictures, provider checks and deleted users in the same container.
- The iOS tests decode the published [`examples/apns/custom-*.json`](../examples/apns) payloads, check that unknown blocks are skipped, and check press retries.

### Phone preview data modes

**Live data** uses the server-rendered blocks that the integration sends to the phone. The preview applies the app's 160 pt total height budget, including 14 pt padding on each Lock Screen edge, or 35 pt total vertical insets for the expanded Island. It picks the first fitting comfortable, compact or tight layout; compact layouts hide secondary subtitles and place adjacent progress/countdown blocks on one row. The **Surface**, **Card width** and **Text** controls let you check narrower cards and larger text without changing the saved definition or its data. Narrow browser panels scale the whole phone rather than changing the selected card width.

If the tightest layout still exceeds the budget, the preview clips at the system limit and shows **Too much content** with the estimated height. Below it, guidance estimates the reduction needed and lists the three largest visible blocks with specific suggestions, such as shortening a header or removing a detail row. Block numbers refer to the original definition when source information is available; template-generated layouts use preview positions. Shared rows and spacing also affect the total, so block heights are approximate. Guidance never edits the draft. Shorten text, reduce rows or move secondary details to the linked Home Assistant page. The server provides the presentation policy alongside preview data; it cannot reliably reject layouts by pixel height because native font measurements, OS versions and accessibility settings vary. Browser fonts and substitute icons approximate SwiftUI, so check the final result on a signed iPhone using the [acceptance plan](iphone-acceptance.md). Delivery/start conditions and visual fit are separate: an activity can run while its content is clipped.

The editor's **Phone preview** offers **Live data** (current entity and calendar values) and **Demo data** (illustrative active values). Demo data fills the configured blocks with sample progress, timers and details, reveals template-controlled sections, and uses up to four configured calendars for template-generated tiles. Literal hidden sections stay hidden. A fully template-generated layout uses an illustrative header, progress bar and timer because its structure cannot be inferred. Templates are not evaluated in demo mode, so conditional alternatives may appear together and samples are not a prediction of the real render.

Changing the mode does not save the draft, alter entities or send anything. **Send demo to my phone** sends the displayed sample content; **Send live preview to my phone** sends the displayed live content, without rendering it again. Both use the saved activity’s recipients and the existing separate two-minute test lifecycle. Save edits first, and wait for the preview to finish updating. The server validates the submitted blocks before dispatch; test buttons do not run actions or change equipment. Timers continue counting down from the preview’s dates while delivery takes place. The browser approximates iOS fonts and icons, so the phone’s styling can differ.
