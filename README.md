# <img src='https://raw.githubusercontent.com/emkay-voice/ovos-home-plugin-shelly/main/icon.png' card_color='#4B9FE1' width='50' height='50' style='vertical-align:bottom'/> ovos-home-plugin-shelly

[Shelly](https://www.shelly.com) devices as one brand of the one home for OpenVoiceOS, [ovos-PHAL-plugin-home](https://github.com/emkay-voice/ovos-PHAL-plugin-home): relays, plugs, dimmers, covers and sensors – the ones that sit behind the switches you already have.

Made for [Emkay](https://emkay.ai), and works on any OVOS with the home plugin.

**All in the house.** Shelly's own local API (RPC over the LAN, Gen2 and newer: Plus, Pro, Gen3, Gen4), through [aioshelly](https://github.com/home-assistant-libs/aioshelly) – Home Assistant's own Shelly library. No cloud and no hub: every Shelly is on the LAN by itself.

## Finding them

In the control panel's page **Home**, under Brands: **Find and pair**. The house finds the Shelly devices on the network (mDNS) and adds them – there's no button to press. Or list them yourself:

```json
"PHAL": {
  "ovos-PHAL-plugin-home": {
    "brands": {
      "shelly": {"devices": ["192.168.1.40", "192.168.1.41"], "username": "admin", "password": "…"}
    }
  }
}
```

(`username`/`password` only if the devices are protected.)

## Rooms

Shelly devices have no rooms. Give them one in the page *Home*: **A new room**, then **Move a device to another room**. The home keeps it.

A relay whose consumption type is *light* in the Shelly app is a light, so "turn off the light in the kitchen" reaches it.

## What comes along

| Shelly | The home |
|---|---|
| `switch` (relays, plugs) | on/off, with power and energy where the device measures them |
| `light` (dimmers) | on/off and brightness |
| `cover` | a blind, by position |
| `input` in button mode | a button: pressed, double, long |
| `temperature`, `humidity`, battery (H&T) | readings, as one device |
| `smoke` (Plus Smoke) | smoke – always said out loud |

Gen1 devices (Shelly 1, 2.5, Plug S …) aren't in this first version.

## Tested

Against Gen2 devices' status and configuration in the tests – not yet against devices of our own. Reports are very welcome in the issues.

## Questions and ideas

Ask, share an idea or show what you made in [Smart home](https://github.com/orgs/emkay-voice/discussions/categories/smart-home) in Emkay's discussions – reading needs no account. Something that doesn't work goes in this repo's [issues](https://github.com/emkay-voice/ovos-home-plugin-shelly/issues).

## License

Apache-2.0. Made by [emkay-voice](https://github.com/emkay-voice), maintained by Andreas Lorensen.

The Shelly logo is a trademark of Shelly Group. It is shown only to say what this plugin works with, taken from [Home Assistant's brands](https://github.com/home-assistant/brands); this plugin is not made or endorsed by them.
