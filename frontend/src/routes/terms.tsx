import { createFileRoute } from '@tanstack/react-router'
import { LegalLayout, LegalList, LegalSection } from '~/components/LegalLayout'
import { LEGAL_CONTACT_EMAIL, LEGAL_ENTITY, LEGAL_JURISDICTION, LEGAL_SITE } from '~/lib/legal'
import { seoHead } from '~/lib/seo'

export const Route = createFileRoute('/terms')({
  head: () =>
    seoHead({
      title: 'Terms of Service — Starter',
      description: 'The terms that govern your use of Starter: accounts, acceptable use, AI-generated content, data, availability, liability and governing law.',
      path: '/terms',
      type: 'article',
    }),
  component: TermsPage,
})

/** Template terms of service. Replace placeholders and adapt to your jurisdiction before launch. */
function TermsPage() {
  return (
    <LegalLayout title="Terms of Service">
      <LegalSection title="1. Agreement">
        <p>
          These Terms of Service govern your use of {LEGAL_SITE} (the “Service”), operated by {LEGAL_ENTITY} ({LEGAL_JURISDICTION}). By creating an account or using
          the Service you agree to these terms. If you do not agree, do not use the Service.
        </p>
      </LegalSection>

      <LegalSection title="2. Accounts">
        <LegalList
          items={[
            'You must provide accurate information and keep your sign-in credentials secure.',
            'You are responsible for activity under your account. Tell us promptly about any suspected unauthorised use.',
            'You must be old enough to form a binding contract in your jurisdiction to use the Service.',
          ]}
        />
      </LegalSection>

      <LegalSection title="3. Acceptable use">
        <p>
          You may use the Service for lawful personal or business purposes. You may not attempt to access other users’ workspaces, probe or bypass security or rate
          limits, interfere with the Service, upload malware, or use the Service to violate the law or the rights of others.
        </p>
      </LegalSection>

      <LegalSection title="4. Your content">
        <p>
          You keep ownership of the content you create. You grant us a limited licence to host, process and transmit it solely to operate the Service for you. You
          are responsible for your content and for having the rights to use it.
        </p>
      </LegalSection>

      <LegalSection title="5. AI-generated content">
        <p>
          The optional agent produces output using large language models and may make mistakes, omit information, or produce output that is not suitable for your
          situation. The Service is not a doctor, therapist, lawyer, financial adviser or other licensed professional, and nothing it produces is professional
          advice. Review important information before relying on it.
        </p>
      </LegalSection>

      <LegalSection title="6. Availability and changes">
        <p>
          The Service is provided on an “as is” and “as available” basis. We may modify, suspend or discontinue features, and we may update these terms; material
          changes will be announced on this page with a new effective date. Continued use after changes means you accept the updated terms.
        </p>
      </LegalSection>

      <LegalSection title="7. Limitation of liability">
        <p>
          To the maximum extent permitted by law, {LEGAL_ENTITY} is not liable for indirect, incidental, special, consequential or punitive damages, or for loss of
          data, profits or goodwill arising from your use of the Service. Nothing in these terms limits liability that cannot be limited by law.
        </p>
      </LegalSection>

      <LegalSection title="8. Termination">
        <p>
          You can stop using the Service and delete your account at any time in Settings. We may suspend or terminate accounts that violate these terms or that put
          the Service or other users at risk.
        </p>
      </LegalSection>

      <LegalSection title="9. Governing law">
        <p>
          These terms are governed by the laws of {LEGAL_JURISDICTION}, without regard to conflict-of-law rules. Questions about these terms can be sent to{' '}
          <a href={`mailto:${LEGAL_CONTACT_EMAIL}`} className="font-semibold text-indigo-300 no-underline hover:underline">
            {LEGAL_CONTACT_EMAIL}
          </a>
          .
        </p>
      </LegalSection>
    </LegalLayout>
  )
}
