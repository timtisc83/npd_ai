# NPD AI workshop game - Proximity Guard

A bilingual (German/English) LAN workshop app adapted from the three-view interaction pattern in `timtisc83/erkundungsrover`: host console, projector view, and participant/team view. Unlike the Rover app's browser-to-browser peer connection, this project uses one server on the host laptop so team workspaces, phase changes, AI chats, and exports are shared over workshop Wi-Fi.

## Features

- Participants join from a phone or laptop, enter a first name, and are randomly assigned to balanced teams (target size three; adjustable by the host).
- Five contexts are shuffled across teams: hospital transport, workshop/tool cart, logistics, cleanroom/ESD, and care/service.
- Team roles are randomized. The host can change roles and contexts, reopen late registration, and set a phase override for an individual team.
- Host controls the shared phase, timer, pause/resume, and time extensions. The beamer view follows the live session.
- Shared team outputs and shared team AI conversation update across devices. Session data stays in memory and can be exported as JSON/CSV; a process restart resets the live session.
- Host-only page includes setup instructions and a Langdock API-key field. The key is held in server memory and is never sent to participant browsers.
- The model selector is populated from Langdock's models endpoint for the configured region/key. It lists the models returned by that API endpoint.
- Workshop evidence packs are attached only when a team asks the AI to analyze them. The assistant is instructed not to invent research evidence.
- A host-provided, local-only reality card is revealed to teams at Phase 06; its contents are excluded from this public repository.
- Arduino Nano ESP32 starter sketch connects to workshop Wi-Fi for a local dashboard and is uploaded through Arduino IDE over USB.

## Run locally on the workshop host laptop

Requirements: Python 3.10+ and internet access from the host laptop to the Langdock API. Participant phones and ESP32 boards only need access to the host laptop over the same Wi-Fi. Do not expose this development server to the public internet. The one extra Python dependency is listed in `requirements.txt` and enables QR-code images.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 server.py
```

Install the dependency listed in `requirements.txt` into the virtual environment before starting the server. Keep the terminal open. On startup the server prints the LAN URL, projector URL, and a one-time host PIN. Open the printed `/host` URL on the host laptop, sign in with the PIN, then enter a Langdock API key with the **Completion API** scope and choose the correct region (EU or US). The key is not persisted to disk and is lost when the process stops. In the host Setup tab, upload the private hospital interview pack and Phase 06 reality card from the separately supplied local-only materials bundle. The server keeps these in memory for the session; it never serves them as static files or commits them to the public repository.

The server binds to `0.0.0.0:3000`. If participants cannot connect, allow inbound TCP port 3000 on the host laptop's private/workshop network profile. Do not port-forward it from the internet. Use a trusted workshop Wi-Fi: LAN HTTP is not intended as a public deployment with TLS.

## Workshop flow

1. Start a new session in `/host`; display its QR code or team URL.
2. Participants join before randomization. Default target size is three; 15 participants produces five teams. The host can redraw before continuing.
3. Start/pause/advance the global phase from the host console. Use the Teams tab for team-specific phase overrides or context/role corrections.
4. Open `/?view=beamer&s=SESSION_CODE` on the projector.
5. Each team works through its shared phase gate and AI chat. In Phase 05, use the USB firmware workflow. Phase 06 is where the host-provided reality card is revealed.
6. Export the session from the host console before stopping the server.

Workshop schedule: 09:00-16:30, including a 60-minute lunch from 12:00-13:00, short transitions, and a 20-minute retro. Phase timer durations are facilitation defaults and can be extended by the host.

## Langdock API

The server uses the OpenAI-compatible Langdock routes:

- `GET https://api.langdock.com/openai/{region}/v1/models`
- `POST https://api.langdock.com/openai/{region}/v1/chat/completions`

The key must have Completion API scope. Model availability depends on the workspace/key and selected region. Some models may reject chat-completion requests; the team UI reports the provider error rather than hiding a model returned by the endpoint.

## ESP32 workflow

The starter sketch is in `firmware/proximity_guard_starter.ino`. Install Arduino IDE, the ESP32 board package, and Soldered's Ultrasonic Distance Sensor easyC library. Replace the Wi-Fi placeholders locally, select Arduino Nano ESP32, and upload over USB. The sketch prints its local dashboard IP over Serial Monitor if Wi-Fi connects. Verify the exact module wiring and polarity against the kit. Never commit actual Wi-Fi credentials.

The local dashboard is served by each ESP32 board. The workshop app does not remotely flash boards and does not discover board IPs automatically.

## Data provenance

See `data/README.md`. Synthetic packs and synthetic pilot CSVs are explicitly marked. The hospital interview pack and the Phase 06 reality card are local-only materials, excluded from GitHub. Load them from the host Setup tab before the workshop; the hospital source statement is not independently verified by this application. Do not describe synthetic practice records as customer research or pilot evidence.

## Project structure

```text
server.py                     LAN server, session state, host auth, Langdock proxy
index.html                    app shell
static/app.css                visual system and responsive layouts
static/app.js                 host, team, projector views and workshop phases
firmware/                     Arduino Nano ESP32 starter and upload guide
data/                         synthetic practice packs and pilot CSVs; private files are git-ignored
```

## Security and privacy notes

- The host PIN is generated at startup unless `HOST_PIN` is set in the host environment.
- The Langdock API key is kept only in process memory. It is not returned in JSON, HTML, logs, exports, or participant browser storage.
- Team chats, team outputs, names, and assignments are shared within the session and included in the host export. They are memory-only; stopping the server clears them.
- The host page is PIN-protected, but this app uses plain HTTP on a local LAN. Use a trusted workshop network and do not make the server internet-facing.
- Do not put secrets, real Wi-Fi credentials, or real participant data in GitHub.

## Reference and inspiration

The host/team/beamer view structure, randomization flow, facilitator phase control, role assignment, and export pattern are inspired by `https://github.com/timtisc83/erkundungsrover`. This project has its own workshop content and LAN-server architecture.
