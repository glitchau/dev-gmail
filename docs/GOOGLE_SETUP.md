# Google Cloud setup (once)

The app reads and tidies your Gmail through the Gmail API, using an OAuth client in your own
Google Cloud project. Nobody else's app is involved. This takes about 15 minutes in the browser;
only you can do it, signed in to your Google account.

Google's console changes its wording from time to time; the steps stay the same. Below,
`mail.example.com` stands for your site's address (`SITE_DOMAIN`).

## 1. Create the project and enable the Gmail API

1. Open https://console.cloud.google.com/ and create a project, e.g. `dev-gmail`.
2. **APIs & Services › Library**: search for **Gmail API** and press **Enable**.

## 2. The consent screen

1. **APIs & Services › OAuth consent screen** (or **Google Auth Platform › Branding**).
2. User type: **External**. App name: `Mail Tidy` (or what you like); support and developer
   e-mail: yours. The support address is shown to whoever connects, so your site's public pages
   point to it when `CONTACT_URL` is empty.
3. **Data access / Scopes**: add `https://www.googleapis.com/auth/gmail.modify` (read, label and
   move mail to the Bin; it cannot delete permanently).
4. **Audience / Test users**: add your Gmail address.
5. **Branding**: application home page `https://mail.example.com/about`, privacy policy
   `https://mail.example.com/privacy`, terms of service `https://mail.example.com/terms`;
   authorised domain `example.com` (your domain). These pages come with the app, are public
   (the app itself still needs a sign-in) and describe your copy: its address and
   `CONTACT_URL`. If Google asks you to prove you own the domain, add it in
   [Google Search Console](https://search.google.com/search-console) as a **Domain** property,
   signed in with the same Google account, and put the TXT record it gives you in your DNS.
6. **Publish the app** (**Audience › Publish app**, "In production"). In "Testing", Google ends
   the app's access after 7 days and you would have to connect again every week. Google warns
   that the app needs verification: for an app only you use, publish it anyway and don't
   submit it for verification (for the Gmail permission that means a demo video and a paid
   security assessment). It stays unverified, which is fine: when you connect, Google shows
   "Google hasn't verified this app"; choose **Advanced › Go to … (unsafe)** for your own app.

## 3. The OAuth client

1. **APIs & Services › Credentials › Create credentials › OAuth client ID**.
2. Application type: **Web application**, name `Mail Tidy`.
3. **Authorised redirect URIs**:
   - `https://mail.example.com/api/gmail/oauth/callback` (your server)
   - `http://localhost:5173/api/gmail/oauth/callback` (development on your PC)
4. Create, then copy the **Client ID** and **Client secret**.

## 4. Give them to the app

They are two settings, plus the site's address for the redirect:

```
GOOGLE_CLIENT_ID=<client id>
GOOGLE_CLIENT_SECRET=<client secret>
PUBLIC_URL=https://mail.example.com
```

On a server set up with [SELF_HOSTING.md](SELF_HOSTING.md): the first two in `.env`, then
`docker compose -f compose.production.yaml up -d` (that compose file sets `PUBLIC_URL` from
`SITE_DOMAIN`). On another host: all three in its settings ([DEPLOY.md](DEPLOY.md)), then
restart the app. On your PC: in `.env`, with `PUBLIC_URL` empty. Never commit them. Then **Settings › Gmail
connection › Connect Gmail** in the app: Google asks you to choose the account and allow the
Gmail permission; you come back to Settings, and the first sync starts.

If a sync fails with "Google has ended this app's access" (`invalid_grant`: the access was
removed, your Google password changed, or the app is back in "Testing"), press **Settings ›
Gmail connection › Reconnect Gmail** and sign in with the same account. The synced data and
rules are kept.

## Taking access away

- In the app: **Settings › Gmail connection › Disconnect** revokes and deletes the stored
  token and the synced metadata.
- In Google: https://myaccount.google.com/permissions › your app › **Remove access**. This works
  even if the server is gone.
