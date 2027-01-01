// The words of the public legal pages. {name} is filled from details.js.
// A section: { h: heading, p: [paragraphs], list: [points], table: [[head], [row], …], after: [paragraphs] }
export const LEGAL_PAGES = {
  terms: {
    path: "/terms", title: "Terms of Service",
    lead: "These terms are the agreement between your business and {company} for using OneNexa.",
    sections: [
      { h: "Who we are", p: [
        "OneNexa is software for running an office: tasks, accounts, compliance, client records, messages, people and AI tools. It is provided by {company}, {address} (GSTIN {gstin}). In these terms, \"we\" means {company} and \"you\" means the business that holds the licence and everyone who uses it on that business's behalf.",
        "By applying for a workspace, or by using OneNexa, you accept these terms and our Privacy Policy. The person who applies confirms that they are allowed to do so for the business."] },
      { h: "Your account", list: [
        "We review every application. A workspace is set up only after we approve it and issue a licence number.",
        "The first account belongs to the Owner, called the Super Admin in OneNexa. The Owner adds the other users and decides what each of them can see and do.",
        "Give us correct business details and tell us when they change.",
        "Each login is for one person and works in one place at a time. Keep passwords private, and remove the login of anyone who leaves your business.",
        "You are responsible for what is done with your logins. Tell us at once if you think someone else has used one."] },
      { h: "Your licence", list: [
        "The licence lets your business use the modules, for the number of users and for the period, written on your invoice or licence.",
        "It is for your business only. You may not sell, rent or share it.",
        "It does not renew by itself. When it ends, sign-in stops for everyone until it is renewed.",
        "Download a backup before the licence ends. For 30 days after it ends you can also ask us for a copy of your data."] },
      { h: "Price and tax", list: [
        "The price is the one shown on your invoice. The invoice says whether GST is included.",
        "Payment is due before the licence is issued, unless we agree otherwise in writing.",
        "A change in price applies only from your next renewal, never during a period you have paid for.",
        "Refunds and cancellation are covered in our Refund and Cancellation Policy."] },
      { h: "Your data", list: [
        "Everything your business puts into OneNexa stays yours. We use it only to run the service for you, to support you, and where the law requires it.",
        "You decide which client and staff details to store. You must have the right to store and use them, and you must give your clients and staff any notice, and take any consent, that the law asks for.",
        "Tell everyone in a meeting before you record or transcribe it.",
        "You can export your records and take a backup while your licence is active."] },
      { h: "Staff activity tracking", p: [
        "The desktop software can show an employer the apps and websites used on an office computer, its idle time and, if the employer turns them on, window titles, file names and screenshots."], list: [
        "If you use it, tell your staff clearly before it starts, and use it only for work computers and lawful reasons.",
        "Screenshots are taken only after the staff member accepts the notice shown on that computer. They can withdraw at any time.",
        "OneNexa does not record what anyone types, and this tracking does not use the microphone or camera."] },
      { h: "What you may not do", list: [
        "Break the law, or store or send anything you have no right to.",
        "Send spam, or message people who have not agreed to hear from you.",
        "Try to see another business's data, get around the licence or user limits, or test our security without written permission.",
        "Copy, take apart or resell the software, except where the law allows it.",
        "Use it in a way that harms the service for others."] },
      { h: "WhatsApp, email and other companies' services", list: [
        "Some features work with services we do not run, such as WhatsApp, Google, Microsoft, Tally and government portals. Their own rules apply to you as well.",
        "Your WhatsApp number is connected as a linked device. WhatsApp may limit or block a number, for example after bulk messages. We cannot prevent or reverse that.",
        "If another company changes or stops its service, the matching feature may change or stop."] },
      { h: "AI and automatic reading", p: [
        "OneNexa can read documents, suggest accounting entries, draft letters and replies, and answer questions. These results can be wrong or incomplete. A person in your business must check them before they are posted, filed, signed or sent."] },
      { h: "Not professional advice", p: [
        "OneNexa is a tool. It does not replace a chartered accountant, company secretary, advocate or other professional. Due dates, tax figures, forms and drafts are there to help you. You remain responsible for checking them, for filing on time, and for any tax, interest, late fee or penalty."] },
      { h: "Availability and updates", list: [
        "We work to keep OneNexa running, but it may stop at times for updates, faults or reasons outside our control.",
        "We may improve, change or remove features. We will give notice before removing a main feature you have paid for.",
        "The desktop software must be kept up to date. Some features stop until it is updated."] },
      { h: "Backups", p: [
        "The Super Admin can download an encrypted backup at any time. They can also turn on a nightly backup, which is saved on their own computer. The backup password is known only to you, and we cannot recover it. Please keep your own backups of anything important."] },
      { h: "Our rights in the software", p: [
        "OneNexa, its design, names and logos belong to {company} or its licensors. You get the right to use the software during your licence, and nothing more. If you send us an idea, we may use it without payment."] },
      { h: "Suspending or ending the service", list: [
        "You may stop using OneNexa at any time.",
        "We may suspend or end a licence if payment is not made, if these terms are seriously broken, or if the law requires it. Where we can, we will first tell you and give you 7 days to put it right.",
        "After the service ends, we keep and delete your data as the Privacy Policy describes."] },
      { h: "Limits on our responsibility", list: [
        "We provide OneNexa with reasonable care, but we do not promise that it will be free of faults or meet every need.",
        "We are not responsible for lost profit, lost business, penalties, or loss that we could not reasonably have expected.",
        "Our total responsibility for all claims in any 12 months is limited to the amount you paid us for those 12 months.",
        "Nothing in these terms limits a responsibility that the law does not allow us to limit."] },
      { h: "Changes to these terms", p: [
        "If we make an important change, we will tell the Super Admin by email or inside OneNexa at least 30 days before it applies. If you do not agree, you may stop using OneNexa before that date."] },
      { h: "Law and disputes", p: [
        "Please contact us first, so we can try to settle any problem within 30 days. Indian law applies to these terms, and the courts at {court} have jurisdiction."] },
      { h: "Contact", p: ["{company}, {address}. Email: {email}."] },
    ],
  },

  privacy: {
    path: "/privacy", title: "Privacy Policy",
    lead: "This page explains what personal data OneNexa holds, why, who else handles it, and how to reach us about it.",
    sections: [
      { h: "Who is responsible", p: [
        "OneNexa is provided by {company}, {address}."], list: [
        "For details about you as our customer, applicant or website visitor, we decide how they are used.",
        "For records that a business keeps inside OneNexa about its clients and staff, that business decides. We only store and process them on its behalf. If your details are in a firm's records, please contact that firm first."] },
      { h: "What we hold", table: [
        ["Kind of data", "Examples", "Why"],
        ["Application and licence", "Business name, PAN, GSTIN, address, contact person, email, mobile", "To review the application, issue the licence and invoice"],
        ["User accounts", "Name, email, phone, role, profile photo, sign-in times, device and IP address", "To sign people in and keep accounts safe"],
        ["Records the firm enters", "Client details, tasks, invoices, documents, portal passwords, DSC details, leads", "To provide the modules the firm uses"],
        ["People and payroll", "Attendance, leave, salary, performance", "To run the firm's HR and payroll"],
        ["Messages", "WhatsApp chats and files, emails and campaigns from accounts the firm connects", "To show, send and search them, and make tasks or leads"],
        ["Meetings", "Recordings in progress, transcripts, minutes", "To write the minutes the user asks for"],
        ["Computer activity", "Apps and websites used, idle time, devices plugged in and, if turned on, window titles, file names and screenshots", "To give the employer the activity report it has chosen"],
        ["Requests and support", "Demo requests, messages to us", "To reply and help"]] },
      { h: "How we use it", list: [
        "To run OneNexa, support you, send service messages and bill you.",
        "To keep the service safe, find faults and prevent misuse.",
        "To meet legal duties, such as tax records.",
        "We do not sell personal data, and we do not show advertisements."] },
      { h: "Google account data", p: [
        "A user can connect a Google account. OneNexa then uses only what the user allows: reading and sending Gmail for the inbox, reminders, leads and campaigns, and Google Drive for the firm's document folders."], list: [
        "OneNexa's use of information received from Google APIs will adhere to the Google API Services User Data Policy, including the Limited Use requirements.",
        "We do not use Google data for advertising, and we do not sell it.",
        "The connection can be removed in OneNexa, or in the security settings of the Google account, at any time."] },
      { h: "AI features", p: [
        "When someone uses an AI feature, the text, file or recording needed for that request is sent to an AI company, which returns the answer. Depending on the feature and the firm's settings this may be Google (Gemini), Groq, OpenAI, Anthropic, Mistral, xAI, DeepSeek, Moonshot (Kimi) or OpenRouter. Voice typing may use the speech service of your browser. Some of these companies are outside India, and each handles the data under its own terms.",
        "Please do not put personal details into an AI question unless they are needed."] },
      { h: "Staff activity tracking", p: [
        "Only the employer can turn on tracking, on computers where its desktop software is installed, and the employer sees the reports. The software shows staff what is shared. Screenshots start only after the staff member accepts, and stop when they withdraw. OneNexa does not record what is typed."] },
      { h: "Who else handles data", table: [
        ["Service", "What it does for OneNexa"],
        ["Railway", "Runs the server (United States)"],
        ["MongoDB Atlas", "Holds the database"],
        ["Vercel", "Serves the website"],
        ["Google, Microsoft, Brevo, SendGrid", "Send email, connect email and Drive accounts that users choose"],
        ["WhatsApp", "Carries messages for numbers the firm connects"],
        ["AI companies listed above", "Answer AI requests"],
        ["Public data services", "Look up trademark, company and GST details"]],
        after: ["We also share data when the law or a court requires it, or if our business is transferred, with the same protection."] },
      { h: "Where data is kept", p: [
        "OneNexa's server is in the United States, so personal data is processed outside India. Some data stays on the firm's own office computer, such as WhatsApp photos and files, older WhatsApp chats, document folders and nightly backups, when the firm sets this up."] },
      { h: "How long we keep it", list: [
        "Firm records: while the licence is active, then for 30 days so the firm can renew or ask for a copy. After that we delete them within 60 days.",
        "WhatsApp chats: the latest 7 days online; older chats move to the firm's office computer when it is set up for this.",
        "Screenshots and detailed computer activity: deleted automatically after the number of days the firm sets.",
        "Our invoices and tax records: as long as tax law requires.",
        "Security logs and anything the law tells us to keep: at least one year, or as long as required."] },
      { h: "How we protect it", list: [
        "Data travels over an encrypted connection.",
        "Sign-in passwords are stored scrambled, so nobody can read them. Portal passwords in the vault are encrypted.",
        "A new customer's records are kept in a database of their own.",
        "Each user sees only what the firm's Super Admin allows.",
        "No system is perfectly safe. If a breach affects personal data, we will tell the affected customers without delay, and report it to the authorities as the law requires."] },
      { h: "Your choices and rights", p: [
        "You can ask us for a copy of your personal data, to correct or delete it, to withdraw consent, or to name someone who can act for you if you cannot. Write to {email} from the address on your account. We answer as soon as we can, and within 90 days at most. We may have to keep some data that the law requires."] },
      { h: "Children", p: [
        "OneNexa is for businesses and is not meant for anyone under 18. If a firm stores a child's details, for example for a tax return, it must have the consent of a parent or guardian."] },
      { h: "Storage in your browser", p: [
        "OneNexa keeps your sign-in and your settings in your browser so that it works. We do not use advertising or tracking cookies."] },
      { h: "Changes", p: [
        "We will change the date on this page when it changes, and tell Super Admins about important changes."] },
      { h: "Questions and complaints", p: [
        "For questions and complaints, write to the {team}, {company}, {address}. Email: {email}. If we do not settle your complaint, you may approach the Data Protection Board of India."] },
    ],
  },

  refund: {
    path: "/refund-policy", title: "Refund and Cancellation Policy",
    lead: "You can ask for a full refund within 7 days of your licence being issued.",
    sections: [
      { h: "Full refund in the first 7 days", p: [
        "If OneNexa does not suit your business, write to {email} within 7 days of the date your licence was issued. We refund the full amount you paid, including GST, and close the workspace. You do not have to give a reason."] },
      { h: "After 7 days", p: ["The price covers a full year and is not refunded after the first 7 days, except when:"], list: [
        "a main feature you paid for does not work, you have told us, and we cannot put it right within 15 working days;",
        "we stop providing OneNexa, or end your licence although you have not broken the terms;",
        "you were charged twice, or the wrong amount."],
        after: ["In the first two cases we refund the full months left on your licence. In the third we refund the extra amount."] },
      { h: "When there is no refund", list: [
        "The licence was suspended or ended because the terms were seriously broken.",
        "You did not use OneNexa, or used only some of its modules or users.",
        "A service we do not run stopped or changed, such as WhatsApp blocking a number.",
        "You changed your mind after the first 7 days."] },
      { h: "How to ask", p: [
        "Email {email} from the address on your account with your business name, invoice number and the reason if there is one. Please download your data first, because the workspace is closed when a refund is made."] },
      { h: "When the money comes", p: [
        "We reply within 2 working days. An approved refund is sent to the account you paid from within 10 working days. We also issue a GST credit note."] },
      { h: "Cancelling", p: [
        "Your licence does not renew by itself, so there is nothing to cancel. If you stop early, you can keep using OneNexa until the end date."] },
      { h: "Before the licence is issued", p: [
        "If you have paid and we do not approve your application, we return the full amount within 10 working days."] },
    ],
  },

  support: {
    path: "/support", title: "Support",
    lead: "Email us and a person will help you. Support is included in your licence.",
    sections: [
      { h: "Contact us", table: [
        ["How", "Where"],
        ["Email", "{email}"],
        ["Hours", "{hours}"]] },
      { h: "How soon we reply", table: [
        ["Problem", "First reply"],
        ["Nobody in your office can sign in, or data looks wrong", "Within 4 working hours"],
        ["One feature does not work", "Within 1 working day"],
        ["A question, or an idea for OneNexa", "Within 2 working days"]] },
      { h: "What to send", list: [
        "Your business name and the page where it happened.",
        "What you were doing, and the message on the screen. A picture of the screen helps.",
        "Whether it is the website or the computer software, and the version shown there."],
        after: ["Never send us a password, an OTP or a DSC PIN. We will not ask for them."] },
      { h: "Included", list: [
        "Help with setting up your workspace and users.",
        "Answers about how each module works.",
        "Fixing faults in OneNexa."] },
      { h: "Not included", list: [
        "Accounting, tax, legal or filing work, or advice on your own matters.",
        "Repairs to computers, networks, DSC tokens, Tally or government portals.",
        "Entering your data for you, unless we have agreed to it separately."] },
      { h: "If you are not satisfied", p: [
        "Write to the {team} at {email} with \"Complaint\" in the subject. We acknowledge a complaint within 2 working days and aim to settle it within 30 days."] },
    ],
  },
};

export const LEGAL_LINKS = [
  ["terms", "Terms"], ["privacy", "Privacy"], ["refund", "Refunds"], ["support", "Support"],
].map(([key, label]) => ({ key, label, path: LEGAL_PAGES[key].path }));
