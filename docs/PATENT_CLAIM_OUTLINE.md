# ResQMesh / ResQNet — Patent Claim Outline (Draft)

> Draft for discussion with an Indian patent agent. This is not legal advice and does not guarantee patentability. A prior-art search and professional claim drafting are required.

## 1. Suggested title

**System and method for multi-channel emergency alert delivery with automatic network fallback and peer-to-peer relay**

Alternative: **Emergency communication system with Internet, SMS and Bluetooth Low Energy mesh fallback**

## 2. Technical field

Emergency communication systems; mobile device networking; fallback communication over cellular data, SMS, and Bluetooth Low Energy (BLE); geospatial responder matching.

## 3. Problem addressed

During an emergency, the sender may have:

- no mobile data or congested Internet,
- weak or unavailable SMS service,
- no direct line of sight to responders,
- no knowledge of which nearby responders are available.

Existing SOS apps generally depend on one channel (Internet or SMS). If that channel fails, the alert is lost.

## 4. Core technical solution

A sender device automatically selects and switches between multiple physical communication channels, without requiring the user to choose a channel:

1. **Internet / push channel**
   - Send SOS and location to a server.
   - Server performs a geospatial query for verified, available responders within a radius.
   - Server sends push notifications to those responder devices.

2. **SMS fallback channel**
   - If Internet is unavailable or the server transmission fails, retrieve a locally cached list of responder telephone numbers.
   - Send an SMS containing the SOS and location to the cached numbers.
   - Use SMS delivery reports to detect failure.

3. **BLE mesh fallback channel**
   - If SMS is unavailable or delivery fails, broadcast a BLE advertisement containing an alert identifier, location, and time-to-live (TTL).
   - Nearby devices scan for the advertisement, verify/deduplicate it, decrement the TTL, and relay it.
   - A relay device with Internet or SMS connectivity forwards the alert to the server or to responders.

4. **Cross-channel coordination**
   - Deduplicate the same alert across Internet, SMS, and BLE.
   - Track acknowledgements and retry on another channel if no acknowledgement is received.
   - Refresh the cached responder list whenever the device is online.

## 5. Candidate technical features for claims

Focus on technical mechanisms, not UI or business rules:

- Automatic multi-channel fallback state machine based on measured channel health.
- Channel health detection using connectivity checks, DNS resolution, socket timeouts, and SMS delivery reports.
- Offline responder cache containing telephone numbers and geospatial metadata.
- BLE advertisement packet format carrying alert ID, location, TTL/hop count, and optional signature.
- Multi-hop BLE relay with duplicate suppression and store-and-forward.
- Cross-channel alert deduplication using a shared alert identifier.
- Delivery acknowledgement and automatic retry over a different channel.
- Battery-aware scanning/advertising duty cycle.
- Server-side geospatial responder selection and push delivery.
- SMS message construction for location delivery when data is unavailable.

## 6. System architecture (for the patent agent)

```
Sender device
  ├── GPS / location provider
  ├── Cellular data modem  ──► Server (geospatial matching + push)
  ├── SMS modem            ──► Cached responder phone numbers
  ├── BLE radio            ──► Nearby relay devices ──► Server / SMS
  └── Fallback controller (channel health + dedup + retry)

Server
  ├── Authentication and responder registry
  ├── Geospatial database (PostGIS)
  ├── Push notification service (FCM)
  └── Alert history and delivery tracking
```

## 7. Example independent claims (starting point only)

### Claim 1 — System

A system for delivering an emergency alert, comprising:

- a sender device comprising a location sensor, a cellular data modem, an SMS modem, a Bluetooth Low Energy (BLE) radio, a processor, and memory;
- the memory storing instructions that, when executed by the processor, cause the sender device to:
  - detect an emergency trigger;
  - determine whether a data channel to a remote server is available;
  - when the data channel is available, transmit an alert message and location data to the server, wherein the server identifies one or more responder devices within a geographic radius and transmits push notifications to the identified responder devices;
  - when the data channel is unavailable or transmission fails, retrieve a cached set of responder telephone numbers and transmit an SMS alert including the location data to the cached responder telephone numbers;
  - when the SMS channel is unavailable or an SMS delivery failure is detected, generate a BLE advertisement packet comprising an alert identifier, the location data, and a time-to-live value, and broadcast the BLE advertisement packet; and
  - receive, at a relay device, the BLE advertisement packet, decrement the time-to-live value, and perform at least one of: forwarding the packet as a further BLE advertisement, and transmitting the alert to the server or by SMS when a communication channel becomes available.

### Claim 2 — Method

A computer-implemented method for emergency alert delivery, comprising:

1. detecting an emergency trigger at a sender device;
2. testing availability of a data channel to a remote server;
3. if the data channel is available, sending an alert and location to the server for geospatial responder matching and push notification;
4. if the data channel is unavailable or the sending fails, sending an SMS alert to a cached set of responder telephone numbers;
5. if SMS is unavailable or delivery fails, broadcasting a BLE advertisement containing an alert identifier, location, and TTL;
6. receiving the BLE advertisement at a relay device, suppressing duplicate alert identifiers, decrementing the TTL, and relaying the alert over BLE, SMS, or the data channel; and
7. recording an acknowledgement or retrying the alert over a different channel when no acknowledgement is received.

### Claim 3 — Computer-readable medium

A non-transitory computer-readable medium storing instructions that, when executed by a processor of a mobile device, cause the mobile device to perform the method of Claim 2.

## 8. Dependent claim ideas

- The channel availability is determined using at least one of a DNS lookup, an HTTP health request, a socket timeout, a signal-strength threshold, and an SMS delivery report.
- The fallback order is selected based on at least one of battery level, radio signal quality, available permissions, and measured latency.
- The cached responder set is refreshed from the server when the data channel is available and includes only responders within a configured radius.
- The BLE advertisement packet includes a cryptographic signature, and a relay device verifies the signature before forwarding.
- Duplicate alerts are suppressed using the alert identifier and a local recently-seen cache.
- The BLE packet includes a hop count or TTL that is decremented at each relay, and forwarding stops when the TTL reaches zero.
- The relay device stores the alert when no channel is available and forwards it later (store-and-forward).
- The server uses a geospatial database query to select responders within a radius of the sender location.
- The SMS alert includes a compact location representation and is split into multiple SMS parts when required.
- The sender device adjusts BLE scan/advertise duty cycles based on battery level or motion state.
- The system sends an acknowledgement from a responder device and triggers a retry over a different channel when no acknowledgement is received within a timeout.

## 9. Technical effect to emphasize

- Alert delivery continues when a single communication channel fails.
- BLE relaying extends the effective range of the alert without cellular infrastructure.
- Automatic channel selection reduces delay and user action during an emergency.
- Deduplication and acknowledgement improve reliability and reduce duplicate alerts.
- Cached responder data enables offline SMS delivery without a live server query.

## 10. Prior-art search terms

Search Indian and international databases for:

- emergency SOS BLE mesh
- offline emergency alert SMS fallback
- multi-channel emergency communication
- Bluetooth mesh emergency beacon
- geofenced responder notification
- store-and-forward emergency messaging
- Bridgefy, FireChat, Briar, GoTenna, and similar mesh/SOS systems
- SOS app with SMS fallback and push notification

## 11. Disclosure warning

The project has been published on GitHub and demonstrated. Public disclosure before filing may affect novelty in India. Before filing:

- avoid publishing new technical details or source code,
- keep dated records of the invention,
- discuss with the patent agent whether any prior disclosure affects filing strategy,
- consider filing a provisional specification before further public disclosure.

## 12. What to send the patent agent

- This outline.
- Architecture diagram and method flowcharts.
- Relevant source files:
  - `android/app/src/main/java/com/resqnet/app/data/SosMesh.kt`
  - `android/app/src/main/java/com/resqnet/app/data/SosSms.kt`
  - `android/app/src/main/java/com/resqnet/app/data/ResponderCache.kt`
  - `android/app/src/main/java/com/resqnet/app/data/ResQApi.kt`
  - `backend/app/main.py`
- Dates of development and public disclosure.
- Any prior-art search results.

## 13. Alternative protection

- **Trademark**: “ResQNet” / “ResQMesh” name and logo.
- **Copyright**: source code and documentation.
- **Design registration**: visual appearance or GUI, if applicable.
- **Trade secret**: keep unpublished technical details confidential.
