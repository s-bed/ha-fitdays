# Fitdays Scale for Home Assistant

Created by Simon Bédard.

Fitdays Scale listens for Bluetooth advertisements from ICOMON/Fitdays AAA-series scales through Home Assistant’s local Bluetooth adapter or ESPHome Bluetooth proxy. The integration captures a settled weight, waits up to 15 seconds for the matching impedance frame, and saves one weigh-in per session. It works without pairing.

## Install and take a reading

1. In Home Assistant 2026.11 or later, open **Settings → Marketplace → Add from link** and enter `https://github.com/s-bed/ha-fitdays`. Open **Fitdays Scale** and choose **Install**.
2. Wake the scale, then select **Fitdays Scale** under **Settings → Devices & services → Discovered**. For manual setup, choose **Add integration → Fitdays Scale** and enter the scale’s Bluetooth address.
3. To calculate BMI, add your height in the integration’s **Configure** dialog. Add your date of birth and sex to also estimate body fat, fat mass, and fat-free mass from impedance. New weigh-ins use the saved profile. To apply it to an earlier weigh-in, choose **Calculate estimates** on that capture. For a shared scale, verify who took the reading before applying the profile or uploading.
4. Step on the scale barefoot and wait for the reading to finish. Open **Fitdays Scale** in the Home Assistant sidebar to see the capture. The integration also exposes sensors for the latest weigh-in.

Weight and impedance come from the scale. The body-composition estimates use an adult foot-to-foot impedance equation published by Wu et al. Results can differ from the Fitdays app. A capture with no impedance can still include BMI if height is configured. [Published equation](https://doi.org/10.1186/s12937-015-0041-0)

## Review and upload to Garmin Connect

Install or update the Garmin Connect custom integration so Home Assistant has the `garmin_connect.add_body_composition` action and an enabled weight sensor for your account. The Fitdays panel reuses that account. Select it and choose **Upload to Garmin** on a capture to send its timestamp, weight, eligible BMI and body-fat percentage. Garmin accepts weights of 20–300 kg, BMI of 10–60, and body fat of 1–70%. Impedance and the two body-mass estimates remain available in Home Assistant. [Garmin Connect body composition action](https://github.com/cyberjunky/home-assistant-garmin_connect#garmin_connectadd_body_composition)

The administrator sidebar keeps the five most recent captures per scale across restarts. **Ignore** and **Restore to review** change a capture’s status. New captures replace the oldest, regardless of status. If Home Assistant loses confirmation during upload, the capture shows **Check Garmin**. Check Garmin Connect before marking it uploaded or retrying. Home Assistant Recorder has its own retention settings for sensor history.

## Bluetooth compatibility

Supported scales broadcast weight (`0xAD`) and impedance (`0xA6`) in the 12-byte manufacturer format for `0xA0AC`. A complete weigh-in requires a settled weight packet. Scales that use other Fitdays Bluetooth protocols require a different decoder. [Broadcast format](https://github.com/kavinduraisamy/beatxp-smart-scale/blob/main/PROTOCOL.md) · [openScale AAA-series weight decoder](https://github.com/oliexdev/openScale/blob/master/android_app/app/src/main/java/com/health/openscale/core/bluetooth/scales/AAAxHandler.kt)

## Development and releases

The workflows follow `ha-c2_pm5`. They validate the packaged integration on Home Assistant 2026.12, run Hassfest and HACS validation, and package stable releases from `main` and numbered previews from `dev` or `codex/**`.

Build a local release with `python .github/scripts/build_release.py dist`. For a preview, pass the manifest version with a `-dev.1` suffix using `--tag`.
