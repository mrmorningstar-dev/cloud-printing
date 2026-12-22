# Cloud printing website

Sign up, choose a file, set how it prints, and follow it to the printer. Made with Next.js, and
built to plain files that the web server ([Caddyfile](../backend/Caddyfile)) serves next to the API.
It also runs on Vercel, with the backend on a server of your own.

## Run it

Start everything with `docker compose up --build` in the [backend](../backend) folder, then open
http://localhost:3000. Emails, such as the one that confirms an account, are at http://localhost:8025.

To see your changes at once, also run this here (it needs Node.js 22.18 or newer) and open
http://localhost:3001:

```sh
npm install
npm run dev
```

## Tests

```sh
npm run check   # types
npm test        # page layout
npm run e2e     # a new account, a pretend printer PC and a printed page, on desktop and phone
```

`npm run e2e` uses the running service from above, and [uv](https://docs.astral.sh/uv/) for the
pretend printer PC.

## Put it on Vercel

1. Import this repository in Vercel with `web` as the root directory. Vercel then publishes every
   push to `main`.
2. Give the project two environment variables:
   - `BACKEND_URL`: the public address of the server, such as `https://print.example.com`
   - `PROXY_SECRET`: a long random text, for example from `openssl rand -hex 32`
3. On the server, add these lines to `backend/.env`, then run `docker compose up -d`:

   ```
   WEBSITE_URL=https://your-project.vercel.app
   PROXY_SECRET=the same text as on Vercel
   ```

The server must be reachable from the internet. With Tailscale, `tailscale funnel` does that.
[proxy.vercel.ts](src/proxy.vercel.ts) sends the API requests on to the server, and files go
straight from the browser to the server. If the live connection cannot be made through Vercel, the
website asks for news every two seconds while a job prints.

## How the code is organised

| Folder | What is in it |
| --- | --- |
| `src/app/(account)` | Sign up, sign in and passwords |
| `src/app/(main)` | Print, jobs, printers and account: everything behind the sign-in |
| `src/components` | Buttons, fields, the drawn printer, the sheet of paper |
| `src/lib` | Talking to the API, opening files, page layout, texts |
| `src/app/globals.css` | Colours, sizes and all animations |

- **Design:** the names of the colours match the variables in the Figma file.
- **Preview:** `src/lib/layout.ts` places the pages exactly like the Windows program does in
  `windows/CloudPrinting/Printing/Layout.cs`. Change both together.
- **Animations** move only for a reason and stay short. Choices made with the keyboard change at
  once, and people who ask their device for less movement get short fades.
- **Files** stay in the browser until the user presses Print.
