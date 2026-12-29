# Dedicated Orion broker

This optional [Mosquitto 2.x](https://mosquitto.org/man/mosquitto-conf-5.html) example separates the hub and Home Assistant on one broker. Use a spare host or IP address if another broker already occupies port 1883. Keep your existing MQTT setup intact.

| Client | TCP port | Login | Can read | Can publish |
| --- | --- | --- | --- | --- |
| Orion hub | 1883 | Anonymous | `orion/+/in` | `orion/+/out`, `orion/+/historical/left`, `orion/+/historical/right` |
| Home Assistant | 1884 | `homeassistant` | `orion/+/out` | `orion/+/in`, [`homeassistant/status`](https://www.home-assistant.io/integrations/mqtt/#birth-and-last-will-messages) |

1. Copy this directory to the broker host. Both listeners initially bind to loopback. Restrict port 1883 to the hub’s reserved IP before changing the first `127.0.0.1` in `mosquitto.conf` to the broker’s private IPv4 address. Any client that reaches this port can submit bed readings.
2. If Home Assistant runs outside the broker’s network namespace, bind port 1884 to the appropriate private address and restrict access to Home Assistant. MQTT here is unencrypted. Keep both ports isolated from the internet and use [TLS](https://mosquitto.org/man/mosquitto-conf-5.html) on 1884 for an untrusted network.
3. Run these commands **inside the copied directory** as the same unprivileged user that will run Mosquitto. Choose a unique password at the prompt. The [`-c` option](https://mosquitto.org/man/mosquitto_passwd-1.html) overwrites existing password files, so the command checks first.

   ```sh
   test -e orion.passwd || mosquitto_passwd -c orion.passwd homeassistant
   chmod 600 orion.passwd bed.acl homeassistant.acl
   mosquitto -c mosquitto.conf
   ```

4. Connect the Home Assistant client to **1884** with the new credentials. Follow the [local cutover](https://github.com/ncbudd/ember-tide/blob/main/docs/bed-cutover.md) to point `dev.orionbed.com` at the broker and restart the hub. Check for both connections in the broker log and live pad temperatures in Home Assistant. When using Home Assistant’s MQTT integration, **Listen to a topic** on `orion/+/out` should show fresh reports. Keep the payload private.

Mosquitto 2.1 warns about `per_listener_settings`. This example uses the syntax shared with 2.0. The cutover guide reports keep-alive issues on some broker versions. If the hub repeatedly reconnects, check the broker logs before relying on automations.
