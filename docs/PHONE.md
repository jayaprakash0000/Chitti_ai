# Chitti on your phone

Chitti is an installable web app (PWA). Once installed it has its own icon, opens full screen, uses your phone's
microphone and speaker, and can show reminder notifications. The phone needs to reach the Chitti server, and the
address must be **https** (browsers only allow the microphone and installation on secure pages).

## Option A: run it on your computer, use it from your phone (quickest)

1. On the computer: `cp .env.example .env`, fill in `POSTGRES_PASSWORD` and an AI key, and set `COOKIE_SECURE=true`.
2. `docker compose --profile phone up --build`
3. Find your temporary address: `docker compose logs tunnel | grep trycloudflare.com`
4. Open that address in Chrome on your phone, create your account, then install (see below).
5. After you have created your account, set `ALLOW_REGISTRATION=false` in `.env` and restart, so nobody else with the link can sign up.

Limits: the computer must stay on, and the address changes every time the tunnel restarts (you would reinstall).
Anyone who learns the address can reach the sign-in page.

## Option B: a permanent address (recommended)

Run the same `docker compose up -d --build` on any server you control, put an https reverse proxy in front of port
3000 (for example Caddy: `chitti.example.com { reverse_proxy 127.0.0.1:3000 }`), and set `APP_URL=https://chitti.example.com`
and `COOKIE_SECURE=true` in `.env`. Install once; it keeps working.

## Installing

- **Android (Chrome):** open the address, then menu (⋮) → *Install app* (or Chitti's own Settings → *Install Chitti on this device*).
- **iPhone (Safari):** Share button → *Add to Home Screen*. Notifications on iPhone need iOS 16.4+ and the installed app.

## A real .apk file?

I could not build one here (the Android toolchain could not be downloaded in my sandbox). If you need an `.apk`,
give your https address to [PWABuilder](https://www.pwabuilder.com), which packages an installed-style Android app from it.
That route is untested by me.

## Making the voice sound as human as possible

- **Best:** Settings → Voice → *Engine: Server*, with `OPENAI_API_KEY` set. Chitti then uses OpenAI's `gpt-4o-mini-tts`,
  which takes acting directions: Classic speaks warm and relaxed, Emperor speaks low, slow and regal. It also detects
  Telugu, Hindi and Tamil speech automatically.
- **Free:** the *Browser* engine picks the most natural voice installed on your device. On Android, install the
  high-quality voices in *Settings → Accessibility → Text-to-speech* (Google). On Windows, Edge offers "Natural" voices.
  Use *Hear this voice* in Settings to compare.
- **Auto read aloud:** the speaker icon at the top right. **Hands-free conversation:** the waves button in the message bar;
  tap the orb to interrupt Chitti, and it keeps listening between turns until you press the red button.
