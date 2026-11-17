# Google Cloud setup (once, before phase 2)

The app reads and tidies your Gmail through the Gmail API, using an OAuth client in your own
Google Cloud project. Nobody else's app is involved. This takes about 15 minutes in the browser;
only you can do it, signed in to your Google account.

Google's console changes its wording from time to time; the steps stay the same.

## 1. Create the project and enable the Gmail API

1. Open https://console.cloud.google.com/ and create a project, e.g. `dev-gmail`.
2. **APIs & Services › Library**: search for **Gmail API** and press **Enable**.

## 2. The consent screen

1. **APIs & Services › OAuth consent screen** (or **Google Auth Platform › Branding**).
2. User type: **External**. App name: `dev-gmail` (or what you like); support and developer
   e-mail: yours.
3. **Data access / Scopes**: add `https://www.googleapis.com/auth/gmail.modify` (read, label and
   move mail to the Bin; it cannot delete permanently).
4. **Audience / Test users**: add your Gmail address.
5. **Publish the app** ("In production"). In "Testing", Google ends the app's access after 7
   days and you would have to connect again every week. Unverified is fine for an app only you
   use: when you connect, Google shows "Google hasn't verified this app"; choose **Advanced ›
   Go to dev-gmail (unsafe)** for your own app. Don't submit it for verification.

## 3. The OAuth client

1. **APIs & Services › Credentials › Create credentials › OAuth client ID**.
2. Application type: **Web application**, name `dev-gmail`.
3. **Authorised redirect URIs**:
   - `https://gmail.mattclout.dev/api/gmail/oauth/callback` (the server)
   - `http://localhost:5173/api/gmail/oauth/callback` (development on your PC)
4. Create, then copy the **Client ID** and **Client secret**.

## 4. Give them to the app

They become two settings (added to `.env.example` in phase 2):

```
GOOGLE_CLIENT_ID=<client id>
GOOGLE_CLIENT_SECRET=<client secret>
```

On your PC: in `.env`. On the server: in the production settings (docs/DEPLOY.md). Never commit
them. Then **Settings › Gmail connection › Connect** in the app.

## Taking access away

- In the app: **Disconnect** (phase 2) deletes the stored token.
- In Google: https://myaccount.google.com/permissions › dev-gmail › **Remove access**. This works
  even if the server is gone.
