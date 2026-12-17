<p align="center">
  <img src="custom_components/ptfield/brand/icon.png" alt="Power Tech Field" width="96">
</p>

# Power Tech Field for Home Assistant

Connect Home Assistant to your **Power Tech Field** time clock:

- **Time Clock card:** employees tap the card, type their 4-digit PIN, see their photo and status, and tap **Clock In**, **Lunch** or **Clock Out**.
- **Who's In card:** photo, name, what they're on (a ticket, Travel, Office, Lunch) and first clock-in time today for everyone on the clock.
- **Entities for automations:** who's working, what they're on, hours today / this week / last week, where their phone last was, and an event for every punch from the phone, the website, Odoo or Home Assistant.

Changes show up within seconds: the integration listens to the time clock's live feed.

Both cards come with the integration. You don't need to install any other cards or add Resources.

---

## 1. Make an API key

You need to be a time clock **admin** for this.

1. Sign in to the time clock website (for example `https://field.powertbs.com`).
2. Open **Settings → API keys & webhooks → New key**.
3. Name it `Home Assistant` and tick **read** and **clock**.
4. Click **Save** and copy the key. It starts with `ptfk_` and is shown only once.

> **Keep the key private.** Anyone with it can see who's working and clock people in and out. If it ever leaks, turn it off on the same page, make a new one, and paste it under **Configure → Connection**.

**Groups decide who may clock in from Home Assistant.** On the time clock, open **Settings → Groups & rules** and tick **Home Assistant** under "Clock in from" for each group that uses the office keypad.

## 2. Install

### From the Marketplace (recommended)

1. In Home Assistant, go to **Settings → Marketplace**.
2. Click **⋮** (top right) → **Custom repositories**.
3. Paste `https://github.com/powertbs/ha-power-tech-field`, choose type **Integration**, and click **Add**.
4. Search for **Power Tech Field** → **Download**.
5. **Restart Home Assistant** (Settings → System → ⏻ → Restart).

### Manually

Copy the `custom_components/ptfield` folder into your Home Assistant `config` folder, so you have
`/config/custom_components/ptfield/manifest.json`. Restart Home Assistant.

## 3. Connect

1. **Settings → Devices & services → + Add integration** → search **Power Tech Field**.
2. Enter the time clock's address (for example `https://field.powertbs.com`) and the API key → **Submit**.

One device, **Power Tech Field**, appears with the hub entities, plus one device per employee.

## 4. Settings (Configure)

On the integration, click **Configure**:

| Menu | What it's for |
|---|---|
| **Connection** | Change the address or paste a new API key. |
| **Replace a photo** | Upload a different picture for someone, on this Home Assistant only. Tick the box to go back to their own photo. |
| **General settings** | What a keypad clock-in records (**Office** or **Shop**), how often to refresh as a backup to the live feed (default 60 s), and how old a location can be before it's hidden (default 120 min). |

**PINs, photos and male / female** are set on the time clock, not here: each person sets their own keypad PIN and photo under **⚙ → My account**, or the office sets them in **People**. Home Assistant picks up changes within a minute. Which picture the keypad shows:

1. a photo you replaced here (**Replace a photo**), else
2. the person's own photo from the time clock, else
3. the male (blue) or female (pink) picture, else a gray one.

## 5. Add the cards to a dashboard

Open your dashboard → **✏️ Edit** → **+ Add card** → search **Power Tech Field**. Pick a card, adjust the options in the editor, and click **Save**.

### Power Tech Field Time Clock

A button that opens the PIN keypad in a pop-up.

- **On the PIN screen:** the shield, a big clock, and 4 dots that fill as digits are typed.
- **Employee screen:** photo, name, status ("You are clocked IN · since 8:58 AM · Office") and **today's schedule** (the tickets they're scheduled on, shown only), with the buttons that apply:
  - clocked out: **Clock In**
  - working: **Lunch** and **Clock Out**
  - on lunch: **End lunch** and **Clock Out**
- **Clock In records the office** (or shop, in General settings). Clocking in to a ticket from the keypad is off by default; turn on **"Let people clock in to a ticket on the keypad"** in General settings to show a **Clock in to a job…** button.
- **After a punch:** a confirmation, then the pop-up closes by itself.
- **When nobody is using it:** the pop-up closes after 8 seconds untouched.
- **Keyboard:** a physical keyboard works too: digits, Backspace, Esc.

```yaml
type: custom:ptfield-time-clock-card
# all optional:
name: Time Clock
subtitle: Clock in / out
icon: ""               # empty = the Power Tech shield; or any mdi: icon
auto_close: 8          # seconds untouched before the pop-up closes (0 = never)
inline: false          # true = show the keypad right on the dashboard (wall tablet)
```

### Power Tech Field Who's In

Everyone on the clock, sorted by who came in first. The ring color shows what they're on: green a ticket, yellow travel, orange lunch, black office. The card hides itself when nobody is on the clock.

```yaml
type: custom:ptfield-whos-in-card
# all optional:
title: Who's In        # leave out for no title
theme: auto            # auto (follows your theme) | light | dark (dark glass, for photo backgrounds)
hide_when_empty: true
show_job: true
show_time: true
```

## Entities

| Entity | What it shows |
|---|---|
| `sensor.power_tech_field_clocked_in` | How many people are on the clock. The `employees` attribute lists name, picture, what they're on (`kind`, `job`, `ticket`, `customer`, `site`), `since`, `first_in`, `hours_today` and location |
| `sensor.power_tech_field_kiosk` | Keypad screen (`idle`, `typing`, `checking`, `employee`, `working`, `result`, `error`) and the employee on screen |
| `sensor.power_tech_field_keypad_display` | Keypad text: `Enter your PIN`, `●●●`, `✖ PIN not recognized` |
| `sensor.power_tech_field_hours_this_week` / `_hours_last_week` | Hours everyone worked together. The `employees` attribute lists each person's hours, highest first |
| `sensor.power_tech_field_last_punch` | The last punch made from Home Assistant |
| `button.power_tech_field_clock_in` / `_clock_out` / `_start_lunch` / `_end_lunch` | The employee-screen buttons (unavailable when they don't apply) |
| `binary_sensor.<name>_on_the_clock` | On while working or on lunch |
| `sensor.<name>_status` | `Working`, `On lunch` or `Off the clock` |
| `sensor.<name>_current_job` | `#2486 Affordable Distributors`, `Travel`, `Office`, `Lunch`, or `Off the clock` |
| `sensor.<name>_hours_today` | Paid hours today, counted live |
| `sensor.<name>_hours_this_week` / `_hours_last_week` | Paid hours, from the time clock's own totals. Attributes: `formatted` (`38h 15m`), `week_start`, and `days` (hours per day) |
| `device_tracker.<name>_location` | Where their phone last was (shown on the **Map**) |

Every employee entity has `employee_id` and `employee_ref` (their Odoo employee id) as attributes.

## Services

| Service | Use |
|---|---|
| `ptfield.punch` | `pin: "1234"`, optional `action: toggle / in / out / lunch_start / lunch_end` |
| `ptfield.clock_in` | By `employee_id` or `employee_ref` (Odoo id). Optional `kind` (`office`, `shop`, `travel`, `ticket`) and `ticket_ref` |
| `ptfield.switch` | Move someone who is working to something else, e.g. `kind: travel` |
| `ptfield.clock_out` / `ptfield.start_lunch` / `ptfield.end_lunch` | By `employee_id` or `employee_ref`, for example "clock everyone out at 7 PM" |
| `ptfield.keypad` | `key: 0-9 / back / clear / enter / cancel / clock_in / clock_out / lunch_start / lunch_end / open / wake`, to drive the keypad from your own buttons. `open` is for a browser_mod pop-up: the integration closes it after 8 s untouched. The built-in card sends `wake` and closes itself. |

The time clock's group rules still apply: if a group may not clock in from Home Assistant, or may not use a kind, the service fails with the reason.

## Events

- `ptfield_time_entry` fires on **every** change on the time clock, from any source (phone, website, Odoo, Home Assistant), with `type` (`started`, `ended`, `updated`, `deleted`), `name`, `employee_ref`, `kind`, `ticket`, `customer`, `started_at`, `ended_at` and `source`.
- `ptfield_punch` fires on every punch made from Home Assistant, with `name`, `action`, `job`, `time` and `worked`.
- `ptfield_punch_failed` fires on a wrong PIN or a refused punch.
- `ptfield_kiosk_idle` fires when a browser_mod pop-up was closed for being idle.

Use them to play a sound, flash a light, or send a notification.

## Good to know

- **Wrong PINs:** after 5 wrong PINs in a row, the keypad locks for 60 seconds. A half-typed PIN clears after 20 seconds.
- **One shared screen:** the keypad screen is shared. Two tablets showing the time clock at the same moment see the same screen.
- **PINs aren't passwords:** PINs are stored in Home Assistant's config in plain text. They're meant to stop buddy-punching.
- **Photos are public URLs:** photos are served at `/ptfield_photos/…` without a login, like anything in HA's `www` folder.

## Troubleshooting

- **"The time clock refused that key":** the key was copied incompletely, turned off, or doesn't have **read**. Make a new one (step 1) and paste it under **Configure → Connection**.
- **"Your group can't clock in from homeassistant":** tick **Home Assistant** under "Clock in from" for that person's group on the time clock.
- **The cards don't appear under "Add card":** restart Home Assistant once after installing, then refresh the browser (Ctrl+F5, or clear the companion app's cache).
