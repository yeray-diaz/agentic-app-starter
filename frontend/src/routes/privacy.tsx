import { createFileRoute } from '@tanstack/react-router'
import { LegalLayout, LegalList, LegalSection } from '~/components/LegalLayout'
import { LEGAL_CONTACT_EMAIL, LEGAL_ENTITY, LEGAL_JURISDICTION, LEGAL_SITE } from '~/lib/legal'
import { seoHead } from '~/lib/seo'

export const Route = createFileRoute('/privacy')({
  head: () =>
    seoHead({
      title: 'Privacy Policy — Starter',
      description:
        'How Starter handles personal data: account data, your private workspace, browser storage, retention, deletion and your rights.',
      path: '/privacy',
      type: 'article',
    }),
  component: PrivacyPage,
})

/**
 * Template privacy policy. Replace the placeholders in `src/lib/legal.ts` and adapt the text to
 * your domain and jurisdiction before publishing a real deployment.
 */
function PrivacyPage() {
  return (
    <LegalLayout title="Privacy Policy">
      <LegalSection title="1. Who we are">
        <p>
          This service (“Starter”, the “Service”) is operated by {LEGAL_ENTITY} (“we”, “us”), based in {LEGAL_JURISDICTION}, at{' '}
          <span className="font-semibold text-white/80">{LEGAL_SITE}</span>. For privacy questions or requests, contact{' '}
          <a href={`mailto:${LEGAL_CONTACT_EMAIL}`} className="font-semibold text-indigo-300 no-underline hover:underline">
            {LEGAL_CONTACT_EMAIL}
          </a>
          .
        </p>
      </LegalSection>

      <LegalSection title="2. What we collect">
        <LegalList
          items={[
            'Account data: your email address, display name, a hashed password if you sign in with email (we never store passwords in plain text), and session records (a hashed token, timestamps and expiry).',
            'Sign-in data from Google or Apple, if you use social sign-in: the provider’s account identifier, email address, verified-email status and name shared by that provider.',
            'Content you create in your private workspace: settings (name, timezone), items, agent conversation messages and notes, and a history of domain events (for example “ItemCreated”) used for reliability and debugging.',
            // scaffold:analytics:start
            'First-party usage analytics: page paths, the referring website host, event names and a few non-sensitive properties, a random visitor identifier kept in your browser’s localStorage, a timestamp, and your account ID when you are signed in. We never put item titles, agent messages, email addresses, passwords or form contents into analytics events.',
            // scaffold:analytics:end
            'Agent tool-call audit: when the agent takes an action in your workspace we record the tool name, sanitized arguments, a short result summary, timestamp and request ID in your workspace. Credential-like fields are redacted before storage.',
            'Connected integrations: if you connect Google Calendar (read-only), we store encrypted OAuth tokens and a short-lived cache of upcoming events so we can show them to you and include them in the agent’s workspace context. Disconnecting deletes the stored tokens and cache.',
            'Technical logs: request paths, timings and request IDs without request bodies or credentials.',
          ]}
        />
      </LegalSection>

      <LegalSection title="3. How we use it">
        <p>
          We use this data only to run the Service: authenticate you, keep each account’s workspace private, provide the features you use (including the optional AI
          agent), keep the Service secure and reliable, and understand aggregate usage. We do not sell personal data and we do not use third-party advertising
          trackers.
        </p>
      </LegalSection>

      <LegalSection title="4. Storage, location and retention">
        <p>
          Data is stored in our database (MongoDB Atlas or the server’s local data volume, depending on the deployment).{' '}
          {/* scaffold:analytics:start */}
          Analytics events expire automatically after the configured retention period (default 180 days).{' '}
          {/* scaffold:analytics:end */}
          Workspace content stays until you delete it, start fresh, or delete your account. When you delete your account we remove your account record, sessions and
          workspace documents.
        </p>
      </LegalSection>

      <LegalSection title="5. Your choices and rights">
        <LegalList
          items={[
            'Export: download a full JSON backup of your workspace in Settings → Export backup.',
            'Start fresh: wipe your workspace content while keeping your settings in Settings → Start fresh.',
            // scaffold:analytics:start
            'Analytics: turn anonymous usage analytics off in Settings → Privacy; Do Not Track is honoured automatically.',
            // scaffold:analytics:end
            'Delete account: remove your account and its data permanently in Settings → Account.',
            `Contact: email ${LEGAL_CONTACT_EMAIL} for access, rectification, erasure, portability or objection requests under applicable law.`,
          ]}
        />
      </LegalSection>

      <LegalSection title="6. Browser storage and notifications">
        <p>
          We use localStorage for your session token and your notification preferences.
          {/* scaffold:analytics:start */}
          If first-party analytics is enabled, a random visitor id and your opt-out choice are also kept there.
          {/* scaffold:analytics:end */}
          We do not use advertising cookies.
          {/* scaffold:push:start */}
          If you enable push reminders, your browser gives us a push subscription endpoint and keys, which we store to deliver the notifications you asked for until
          you turn reminders off or disconnect the browser.
          {/* scaffold:push:end */}
        </p>
      </LegalSection>

      <LegalSection title="7. AI processing">
        <p>
          When you use the agent, your message and the workspace snapshot needed to answer (items, profile name/timezone, notes, connected calendar events and
          retrieved long-term memories) are sent to Atlas Agent Engine and its configured model provider to generate the reply. Do not enter sensitive data you do
          not want processed for this purpose.
        </p>
      </LegalSection>

      <LegalSection title="8. Changes">
        <p>We may update this policy as the Service evolves. Material changes will be announced on this page with a new effective date.</p>
      </LegalSection>
    </LegalLayout>
  )
}
