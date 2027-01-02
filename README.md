# POD Sentinel

**Order Monitoring for Printify**

*Find problems before your customers do.*

**Built for POD merchants, by a POD merchant.**

[User guide (PDF)](POD%20Sentinel%20User%20Guide.pdf) · [About POD Sentinel](POD%20Sentinel%20-%20About.pdf) · [What's new in 1.2.0](CHANGELOG.md)

POD Sentinel monitors Printify orders and shows which ones need attention. Open the dashboard to see urgent orders, check why an order was flagged, and follow its tracking link. The app runs on your computer and uses the Printify API with read-only access.

Hover over **Estimated Completion Time** for recent processing, production and shipping averages. In Settings, adjust production and shipping thresholds separately for US, extended US and international destinations.

## Download POD Sentinel

[Download the latest release and checksums](https://github.com/zholley/POD-Sentinel/releases/latest) · [Report an issue](https://github.com/zholley/POD-Sentinel/issues) · [Contribute](CONTRIBUTING.md)

Open the latest release and choose the file under **Assets** that ends with the suffix for your computer. Each installer includes the version number.

| Platform | Filename ending | How to start |
| --- | --- | --- |
| Windows 10 or 11, x64 | `Windows-x64-Setup.exe` | Open POD Sentinel from Start. |
| Mac with Apple Silicon (M-series) | `macOS-arm64.pkg` | Open Applications → POD Sentinel → POD Sentinel.command. |
| Mac with Intel processor | `macOS-x86_64.pkg` | Open Applications → POD Sentinel → POD Sentinel.command. |

Python is included. The installers are unsigned. Mac packages are also unnotarized and still need testing on physical Macs. Your operating system may block installation. See [installation details](DISTRIBUTION.md).

## Getting started

If you downloaded this repository, see [Running from source](#running-from-source).

The dashboard opens in your browser at [127.0.0.1:8765](http://127.0.0.1:8765/). The Windows launcher runs monitoring in the background without a persistent console. Closing the browser leaves the monitor running. Open POD Sentinel again using the same shortcut or launcher to return to the dashboard without starting another monitor. To stop monitoring, click the red power button in the header and choose **Exit**. Any active sync finishes before shutdown. If launched in a console, you can also press **Ctrl+C** there.

### Connect your Printify store

1. In Printify, go to **Account & Help → Connections** to create a personal access token. You can also use **Create a Printify API token** in POD Sentinel under **Settings → Printify Access**.
2. In Printify, select only `shops.read`, `orders.read`, `catalog.read`, and `print_providers.read`. These allow POD Sentinel to read stores, orders, product information, and provider names.
3. Paste your token into **Personal access token** and click **Test & save token**. This verifies access to your stores.
4. Select your store, check the time zone and import window, then click **Save all settings** at the bottom right.
5. Click **Refresh**. Check the last successful sync time and compare a few orders with Printify.

Each user needs their own token. Never put tokens in a GitHub issue, screenshot, or source file. Shopify order numbers appear when Printify supplies them. No Shopify app is required.

After a successful sync, **Refresh** counts down for five minutes. Changing the selected stores or import window lets you refresh immediately. A failed sync does not start a new cooldown. If Printify asks the app to wait, the countdown honors that delay even after settings changes.

## Reading the dashboard

The overview bar shows order counts. **Orders with issues** divides the distinct orders in All Issues by all imported orders in the selected window. Hover for the counts. **Shipped** includes delivered orders, so the counts can overlap. **Immediate attention** lists only urgent orders. Open **All Issues** to see every active alert, search orders, or filter by date, provider, and status.

| Issue | What it means |
| --- | --- |
| Production Warnings | Production has reached the warning threshold. |
| Production Overdue | Production has reached the overdue or severe threshold. |
| Shipping Warnings | Delivery remains unconfirmed after the configured number of days since fulfillment. Check tracking before assuming a delay. |
| Shipping Exceptions | Printify reports a shipping issue on at least one item in the order. |

**All Issues** counts each affected order once. An order can have multiple issues, and some alerts fall outside the four categories. For example, if the production start is missing, POD Sentinel flags the order using its age and labels that estimate separately.

Click an order to review the issue, products, timestamps, and shipment links. **Acknowledge** keeps the alert visible. **Snooze** hides it for 24 hours. **Dismiss** and **Resolve** hide that specific alert. A more severe alert can still appear later. These actions only affect POD Sentinel.

Restore dismissed or resolved alerts in **Alert History**. Select entries to permanently delete their history. Orders stay intact. Use **Help & User Guide** for searchable instructions.

### Monitoring and analytics

- **Import window** defaults to 30 days. Orders are grouped by creation date in your saved time zone. Increase the window and refresh to review older orders. Shortening the window leaves stored records intact.
- **Follow-Up Manager** lets you set an optional follow-up date on a manual or order-linked entry. The Follow-up reminders switch saves immediately and defaults to on. With both reminders and desktop notifications enabled, POD Sentinel sends one reminder per due date in your configured time zone. Missed reminders are grouped when monitoring resumes. Change the date to reschedule or clear it to cancel. Due reminders stay in the header until dismissed in that browser or completed. Track packages, set priority, edit notes and record the Printify ticket submission date.
- **Normal and Holiday profiles** let you set different thresholds. Select the first and last dates on the calendar, enable automatic switching, and save. Both dates are included. Normal thresholds resume the next day. The range repeats annually in your configured time zone and can cross New Year's Day. The calendar shows the current or next occurrence. February 29 falls on February 28 in non-leap years. **Reset** immediately clears the saved dates and turns off automatic switching. Your manual profile and thresholds stay unchanged.
- **Provider Analytics** charts average production time by provider and order creation date. Each completed line item with both timestamps contributes one sample. Select a point to see its average and sample count. Provider totals cover all imported orders in the window. Shipping averages run from fulfillment to confirmed delivery. Total days include the time from order placement, including holds. Each delivered package counts once per matched provider when the required dates are available. A provider without a published name appears as `Routed-Unknown (#ID)`.
- **CSV exports** include all matching rows across pages. Order exports exclude identifying fields by default. Review every export before sharing.

## Local data and privacy

| Platform | Order database and snapshot | API token |
| --- | --- | --- |
| Windows | `%LOCALAPPDATA%\POD Sentinel` | Windows Credential Manager |
| macOS | `~/Library/Application Support/POD Sentinel` | macOS Keychain |

The local dashboard has no separate login. Use it on a trusted computer. The SQLite database and snapshot contain unencrypted customer information. Keep both out of source control and shared folders.

**Settings → Local storage** lets you create or restore one snapshot. **Delete data and token** removes the local database, snapshot, and saved token. Previously exported CSV files remain on disk.

## Troubleshooting

- **Dashboard won't open** — Open the launcher again and check that port 8765 is available to POD Sentinel.
- **Orders are missing** — Check the selected store, import window, and token permissions. Refresh again after an interrupted sync.
- **Provider details are missing** — Check the catalog and print provider permissions. The provider directory is cached for up to a day, and some IDs may remain unnamed.

## Running from source

Use Python 3.12. On Windows, run **Setup.cmd** once to install dependencies and optionally create a desktop shortcut. Use **Launch.cmd** afterward. For macOS setup and platform limitations, see [Platform support](PLATFORMS.md).

With the project virtual environment active, run the checks before building.

```sh
python -m unittest
python launch.py --self-test
```

The [Native checks workflow](.github/workflows/native.yml) targets Windows x64, Apple Silicon, and Intel Macs. See [Distribution instructions](DISTRIBUTION.md) for packaging, testing, and signing limitations.

## Contributing and license

Have an improvement in mind? [Read the contribution guide](CONTRIBUTING.md) to report bugs, suggest features, or submit a pull request.

Copyright © 2026 Zack Holley. POD Sentinel is available under the [MIT License](LICENSE).

---

POD Sentinel is an independent application and is not affiliated with, endorsed by, or sponsored by Printify.
