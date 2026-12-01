# Circuit Mapper for Home Assistant

Find out which breaker every outlet is on, using the energy monitor you already have.

Turn on **Mapping mode**, type where you are into **Current location**, plug a hair dryer or space heater into an outlet and switch it on. Circuit Mapper watches your monitor's power sensors for the jump and logs the result:

> **Kitchen, left of sink → Range Power** · +1,480 W · leg Total Power A

When you're done, the **Circuit map** to-do list has one line per outlet you tested, and the **Last detection** sensor groups them by circuit.

Works with any CT clamp monitor that gives Home Assistant one power sensor per circuit: Refoss EM16/EM06, Emporia Vue (ESPHome), IoTaWatt, Shelly EM/Pro 3EM, Sense, CircuitSetup and others.

## What it detects

| You see | Meaning |
|---|---|
| `Location → <circuit>` | The outlet is on that monitored branch circuit. |
| `… leg Total Power A` | The mains leg (phase) the circuit is on. Two legs means a 240 V circuit. |
| `Location → <circuit A> + <circuit B>` | Two clamps rose together, for example both halves of a double-pole breaker. |
| `Location → Unmonitored circuit` | A mains leg rose but no branch clamp did: that outlet is on a breaker you're not monitoring. Needs mains sensors. |

## Install

### HACS (custom repository)

1. HACS → ⋮ → **Custom repositories** → add this repository's URL, type **Integration**.
2. Install **Circuit Mapper** and restart Home Assistant.

### Manual

Copy `custom_components/circuit_mapper` into your Home Assistant `config/custom_components/` folder and restart.

## Set up

**Settings → Devices & services → Add integration → Circuit Mapper**

| Field | What to pick |
|---|---|
| Branch circuit power sensors | One power sensor per monitored breaker. |
| Mains / leg power sensors | Optional. Whole-house power per leg/phase. Adds leg info and unmonitored-circuit detection. |
| Notify service | Optional. Your phone's `mobile_app_…` service, so each detection pops up on the phone you carry. |
| Settle time | How long to wait after the first jump for other channels to report. Your monitor's update interval plus a few seconds (default 20 s). |

You can add more than one entry, for example one per panel.

### Entities

| Entity | Purpose |
|---|---|
| `switch.<name>_mapping_mode` | Detection runs only while this is on. Always off after a restart. |
| `text.<name>_current_location` | Where the test load is plugged in right now. |
| `number.<name>_detection_threshold` | Minimum jump that counts (default 700 W). |
| `sensor.<name>_last_detection` | Latest result. Attributes: `active_channels` (live), `legs`, `delta_w`, `circuit_map`. |
| `todo.<name>_circuit_map` | The log. Edit, check off or delete items; add your own notes. |

It also fires a `circuit_mapper_detection` event with the location, channels, legs and wattage, for your own automations.

## How to map a house

1. Turn on **Mapping mode** from your phone.
2. Type the location, for example `Bedroom 2, by window`.
3. Plug in the hair dryer, switch it on **high**, and leave it on until the detection arrives. That takes your monitor's update interval plus the settle time: about 30–45 s for a monitor that updates every 15 s.
4. Switch it off and **wait one update interval** before switching it on at the next outlet, so the monitor sees it go off.
5. Repeat. Then rename your circuit sensors and assign areas using the circuit map.

Tips:

- Keep other big loads (dryer, oven, AC) off while mapping, or raise the threshold above them.
- A 1,500 W hair dryer on high is ideal. Low settings (~600 W) may sit under the default threshold.
- No detection and no "unmonitored" entry? Check the outlet has power, and that your mains sensors are configured.

## Dashboard example

```yaml
type: vertical-stack
cards:
  - type: entities
    entities:
      - switch.circuit_mapper_mapping_mode
      - text.circuit_mapper_current_location
      - sensor.circuit_mapper_last_detection
      - type: attribute
        entity: sensor.circuit_mapper_last_detection
        attribute: active_channels
        name: Load seen on
  - type: markdown
    title: Circuit map
    content: >
      {% set m = state_attr('sensor.circuit_mapper_last_detection', 'circuit_map') or {} %}
      {% for circuit, places in m.items() %}
      **{{ circuit }}**: {{ places | join(', ') }}

      {% endfor %}
  - type: todo-list
    entity: todo.circuit_mapper_circuit_map
```

## Development

```bash
pip install -r requirements_test.txt
pytest
```

The step detector (`detector.py`) has no Home Assistant imports and is unit tested on its own; `tests/test_integration.py` runs the integration end to end in a Home Assistant test instance.

## License

MIT
