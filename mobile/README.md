# Sentinel mobile app (Expo SDK 58, React Native, TypeScript)

![Trade, Risk and Copilot screens](screenshots.png)

| Screen | What it does |
|---|---|
| **Trade** | Live ES order book with depth bars (WebSocket), last price, position and P&L, market or limit orders (tap a price), recent trades |
| **Risk** | Today's P&L and losing streak, every tilt alert with its evidence, proactive copilot nudges, and your own rules (daily loss limit, opt-in cooldown) |
| **Copilot** | Chat with the AI copilot; each answer shows which tools it checked and how many tokens it used |
| **Settings** | Server URL and trader ID |

A **risk banner** sits on every screen: calm / caution / tilt, a score bar, the top alerts and a live cooldown countdown. The Risk tab shows a colored dot whenever you're not calm.

**Design notes**
- **Live data over WebSockets** with automatic reconnect and exponential backoff; account P&L refreshes every second and right after each order.
- **Typed API client** (`src/api.ts`) mirrors the gateway's responses, so a backend change shows up as a type error.
- **Errors are shown, not swallowed**: a cooldown rejection shows the server's message, and a missing AI key shows a clear "copilot is off" note.
- **Minimal dependencies**: core React Native components plus `react-native-safe-area-context`. Four screens don't need a navigation library.

**Verified:** TypeScript type-check passes, Metro bundles it, and the web build was driven by a headless browser against the live gateway (screenshots above). That test also caught a bug: the rules form showed defaults instead of the trader's saved settings, now fixed. Not yet run on a physical phone.

## Run it

```bash
# 1. Start the gateway (see ../README.md)
cd ../gateway && uvicorn server:app --host 0.0.0.0 --port 8000

# 2. Start the app
cd ../mobile
npm install
npx expo start          # scan the QR code with Expo Go, or press w for web
```

On a phone, open **Settings** and enter your computer's local IP (for example `http://192.168.1.20:8000`), not `localhost`.
