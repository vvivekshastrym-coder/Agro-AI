import React, { useState } from "react";
import { Link } from "react-router-dom";

const OFFICIAL_COMPANY_EMAIL = "agroai2050@gmail.com";
const CEO_EMAIL = "vvivekshastrym@gmail.com";

const CATEGORIES = [
  "General Enquiry",
  "Farmer Support",
  "Business Partnership",
  "Investor Enquiry",
  "Drone Services Partnership",
  "Technology Collaboration",
  "Media and Press",
  "Other",
];

export default function Contact() {
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [organization, setOrganization] = useState("");
  const [category, setCategory] = useState("");
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [privacyConsent, setPrivacyConsent] = useState(false);
  const [companyFax, setCompanyFax] = useState(""); // honeypot

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successData, setSuccessData] = useState<{ reference: string; message: string; contact: string } | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccessData(null);

    if (!fullName.trim() || fullName.trim().length < 2) {
      setError("Please enter your full name (at least 2 characters).");
      return;
    }
    if (!email.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      setError("Please enter a valid email address.");
      return;
    }
    if (phone.trim() && !/^[\d\+\-\s\(\)]{7,25}$/.test(phone.trim())) {
      setError("Please enter a valid phone number (digits, +, -).");
      return;
    }
    if (!category) {
      setError("Please select an enquiry category.");
      return;
    }
    if (!subject.trim() || subject.trim().length < 2) {
      setError("Please provide a brief subject line.");
      return;
    }
    if (!message.trim() || message.trim().length < 10) {
      setError("Please enter your message (at least 10 characters).");
      return;
    }
    if (!privacyConsent) {
      setError("You must agree to the privacy policy to submit your enquiry.");
      return;
    }

    setLoading(true);
    try {
      const baseUrl = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "https://www.agroai.live").replace(/\/+$/, "");
      const res = await fetch(`${baseUrl}/api/contact/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          full_name: fullName.trim(),
          email: email.trim().toLowerCase(),
          phone: phone.trim() || null,
          organization: organization.trim() || null,
          enquiry_category: category,
          subject: subject.trim(),
          message: message.trim(),
          privacy_consent: privacyConsent,
          company_fax: companyFax || null,
        }),
      });

      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail?.error?.message || data.detail || "Submission failed. Please try again.");
      }

      setSuccessData({
        reference: data.submission_reference || "AGRO-CN-RECORDED",
        message: data.message || "Thank you! Your message has been received.",
        contact: data.company_contact || OFFICIAL_COMPANY_EMAIL,
      });

      // Clear form
      setFullName("");
      setEmail("");
      setPhone("");
      setOrganization("");
      setCategory("");
      setSubject("");
      setMessage("");
      setPrivacyConsent(false);
    } catch (err: any) {
      setError(err.message || "Could not connect to server. Please try again or email agroai2050@gmail.com directly.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="p-4 flex flex-col gap-6 lg:p-8 max-w-6xl mx-auto pb-24">
      <Link to="/" className="text-sm font-semibold text-forest hover:underline inline-flex items-center gap-1.5">
        ← Back to Home
      </Link>

      {/* Hero Banner */}
      <div className="rounded-3xl bg-gradient-to-br from-[#153A20] via-[#1F4D2B] to-[#2D6A4F] text-[#FFF8EC] p-6 lg:p-10 shadow-md">
        <div className="inline-flex items-center gap-2 bg-white/15 px-3 py-1 rounded-full text-xs font-semibold tracking-wider uppercase mb-3">
          <span>🌱</span> Official Agro AI Contact
        </div>
        <h1 className="text-2xl lg:text-4xl font-bold tracking-tight text-white mb-3">
          Let's grow a smarter agricultural future together.
        </h1>
        <p className="text-sm lg:text-base text-sand/90 max-w-2xl leading-relaxed mb-6">
          Have a question, partnership proposal or business enquiry? Our team would love to hear from you. Connect with Agro AI and help us build a smarter future for agriculture.
        </p>
        <div className="flex flex-wrap gap-2 text-xs font-medium">
          <span className="bg-white/10 px-3 py-1 rounded-full border border-white/20">🌾 Farmer Support</span>
          <span className="bg-white/10 px-3 py-1 rounded-full border border-white/20">🤝 Business Partnerships</span>
          <span className="bg-white/10 px-3 py-1 rounded-full border border-white/20">🚁 Drone Services</span>
          <span className="bg-white/10 px-3 py-1 rounded-full border border-white/20">💡 Tech Collaboration</span>
          <span className="bg-white/10 px-3 py-1 rounded-full border border-white/20">💼 Investor Enquiries</span>
        </div>
      </div>

      {/* Grid: Form (Left) & Leadership / Cards (Right) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        
        {/* Left: Contact Form (7 cols) */}
        <div className="lg:col-span-7 bg-white rounded-3xl p-6 lg:p-8 border border-slate-200 shadow-sm">
          <h2 className="text-xl font-bold text-slate-900 mb-1">Send us a message</h2>
          <p className="text-xs text-slate-500 mb-6">Fill out the details below and our team will get back to you promptly.</p>

          {error && (
            <div className="mb-6 p-4 rounded-2xl bg-red-50 border border-red-200 text-xs text-red-800 leading-relaxed">
              ⚠️ {error}
            </div>
          )}

          {successData && (
            <div className="mb-6 p-5 rounded-2xl bg-emerald-50 border border-emerald-200 text-emerald-950">
              <div className="flex items-start gap-3">
                <span className="text-2xl">✅</span>
                <div>
                  <h3 className="font-bold text-sm text-emerald-900">Enquiry Received Successfully!</h3>
                  <p className="text-xs text-emerald-800 mt-1">{successData.message}</p>
                  <div className="mt-3 bg-white border border-emerald-200 rounded-xl px-3 py-2 inline-block">
                    <span className="text-[10px] uppercase tracking-wider text-emerald-700 block font-semibold">Reference ID</span>
                    <strong className="font-mono text-sm text-emerald-950">{successData.reference}</strong>
                  </div>
                  <p className="text-[11px] text-emerald-700 mt-2">
                    Routed to <strong>{successData.contact}</strong>. Please quote this reference in follow-ups.
                  </p>
                </div>
              </div>
            </div>
          )}

          <form onSubmit={handleSubmit} className="flex flex-col gap-4 text-xs">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">
                Full Name <span className="text-red-500">*</span>
              </label>
              <input
                type="text"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Enter your full name"
                required
                className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-forest focus:border-transparent"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Email Address <span className="text-red-500">*</span>
                </label>
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com"
                  required
                  className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-forest focus:border-transparent"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Phone Number <span className="text-slate-400 font-normal">(Optional)</span>
                </label>
                <input
                  type="tel"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  placeholder="+91 98765 43210"
                  className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-forest focus:border-transparent"
                />
              </div>
            </div>

            <div>
              <label className="block font-semibold text-slate-700 mb-1">
                Organization / Company <span className="text-slate-400 font-normal">(Optional)</span>
              </label>
              <input
                type="text"
                value={organization}
                onChange={(e) => setOrganization(e.target.value)}
                placeholder="Farm / FPO / Company / Institute"
                className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-forest focus:border-transparent"
              />
            </div>

            <div>
              <label className="block font-semibold text-slate-700 mb-1">
                Enquiry Category <span className="text-red-500">*</span>
              </label>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                required
                className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-forest focus:border-transparent"
              >
                <option value="">Select enquiry category</option>
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>

            <div>
              <label className="block font-semibold text-slate-700 mb-1">
                Subject <span className="text-red-500">*</span>
              </label>
              <input
                type="text"
                value={subject}
                onChange={(e) => setSubject(e.target.value)}
                placeholder="Brief summary of your enquiry"
                required
                className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-forest focus:border-transparent"
              />
            </div>

            <div>
              <label className="block font-semibold text-slate-700 mb-1">
                Message <span className="text-red-500">*</span>
              </label>
              <textarea
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                rows={4}
                placeholder="Tell us how we can help or collaborate..."
                required
                className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-forest focus:border-transparent resize-y"
              />
            </div>

            {/* Honeypot */}
            <input
              type="text"
              name="company_fax"
              value={companyFax}
              onChange={(e) => setCompanyFax(e.target.value)}
              style={{ display: "none" }}
              tabIndex={-1}
              autoComplete="off"
            />

            <div className="flex items-start gap-2 pt-1">
              <input
                type="checkbox"
                id="consentCheck"
                checked={privacyConsent}
                onChange={(e) => setPrivacyConsent(e.target.checked)}
                required
                className="mt-0.5 rounded border-slate-300 text-forest focus:ring-forest cursor-pointer"
              />
              <label htmlFor="consentCheck" className="text-xs text-slate-600 leading-normal cursor-pointer">
                I agree to the processing of my contact information in accordance with Agro AI's Privacy Policy. We never sell your data to third parties.
              </label>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="mt-2 w-full py-3 rounded-2xl bg-forest hover:bg-forest-light text-white font-bold text-sm transition-all shadow-sm disabled:opacity-50"
            >
              {loading ? "Submitting message..." : "Send Message"}
            </button>
          </form>
        </div>

        {/* Right: Leadership & Channels (5 cols) */}
        <div className="lg:col-span-5 flex flex-col gap-5">
          
          {/* CEO Leadership Card */}
          <div className="bg-gradient-to-b from-white to-emerald-50/50 rounded-3xl p-6 border-2 border-emerald-800/30 shadow-sm">
            <div className="flex items-center justify-between mb-3">
              <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-800 bg-emerald-100 px-2.5 py-0.5 rounded-full">
                Leadership Profile
              </span>
              <span className="text-[11px] font-semibold text-emerald-800">Direct Channel</span>
            </div>

            <div className="flex items-center gap-3.5 mb-3.5">
              <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-[#153A20] to-[#2D6A4F] text-[#FFF8EC] font-extrabold text-base flex items-center justify-center shadow-sm">
                VSM
              </div>
              <div>
                <h3 className="font-bold text-base text-slate-900 leading-snug">Vivek Shastry M</h3>
                <p className="text-xs font-semibold text-emerald-800">Founder &amp; Chief Executive Officer (CEO), Agro AI</p>
              </div>
            </div>

            <p className="text-xs text-slate-600 leading-relaxed mb-4">
              "Leading Agro AI's vision to build intelligent, accessible and technology-driven solutions for the agricultural ecosystem."
            </p>

            <div className="bg-white rounded-2xl p-3.5 border border-emerald-100 mb-3.5">
              <span className="text-[10px] font-bold uppercase text-emerald-700 tracking-wider block mb-0.5">
                Direct CEO Correspondence
              </span>
              <a
                href={`mailto:${CEO_EMAIL}?subject=Strategic%20Enquiry%20for%20CEO%20-%20Agro%20AI`}
                className="font-mono text-xs font-bold text-slate-900 hover:text-emerald-800 break-all"
              >
                {CEO_EMAIL}
              </a>
              <span className="block text-[11px] text-slate-500 mt-1">
                Reserved for strategic partnerships, investor relations, and corporate governance.
              </span>
            </div>

            <a
              href={`mailto:${CEO_EMAIL}?subject=Strategic%20Enquiry%20for%20CEO%20-%20Agro%20AI`}
              className="block w-full py-2.5 rounded-xl border border-emerald-800 text-emerald-900 font-semibold text-xs text-center hover:bg-emerald-50 transition"
            >
              Direct CEO Correspondence →
            </a>

            <div className="mt-3.5 pt-3 border-t border-emerald-100 text-[11px] text-slate-500">
              ℹ️ <strong>Founding Team:</strong> Agro AI has three founding members in total: one Founder &amp; CEO (Vivek Shastry M) and two Co-founders.
            </div>
          </div>

          {/* Official Company Contact Card */}
          <div className="bg-white rounded-3xl p-6 border border-slate-200 shadow-sm">
            <div className="flex items-center justify-between mb-3">
              <span className="text-[10px] font-bold uppercase tracking-wider text-slate-700 bg-slate-100 px-2.5 py-0.5 rounded-full">
                Official Company Contact
              </span>
              <span className="text-[11px] font-semibold text-forest">General Inquiries</span>
            </div>

            <div className="bg-slate-50 rounded-2xl p-3.5 border border-slate-200 mb-4">
              <span className="text-[10px] font-bold uppercase text-slate-500 tracking-wider block mb-0.5">
                Primary Company Email
              </span>
              <a
                href={`mailto:${OFFICIAL_COMPANY_EMAIL}`}
                className="font-mono text-sm font-bold text-forest hover:underline break-all"
              >
                {OFFICIAL_COMPANY_EMAIL}
              </a>
              <span className="block text-[11px] text-slate-500 mt-1">
                Official email for general enquiries, farmer support, technology questions, and press.
              </span>
            </div>

            <div className="flex flex-col gap-2.5 text-xs text-slate-700 mb-4">
              <div className="flex items-start gap-2">
                <span>🌾</span>
                <span><strong>Farmer Support:</strong> Disease diagnosis and market price guidance.</span>
              </div>
              <div className="flex items-start gap-2">
                <span>🤝</span>
                <span><strong>Business Partnerships:</strong> Collaborations for agri-input companies and FPOs.</span>
              </div>
              <div className="flex items-start gap-2">
                <span>🚁</span>
                <span><strong>Drone Services Network:</strong> Onboarding for certified drone pilots.</span>
              </div>
            </div>

            <a
              href={`mailto:${OFFICIAL_COMPANY_EMAIL}`}
              className="block w-full py-2.5 rounded-xl border border-slate-300 text-slate-700 font-semibold text-xs text-center hover:bg-slate-50 transition"
            >
              Email Official Company Contact →
            </a>
          </div>

          {/* Guarantee */}
          <div className="rounded-2xl p-4 bg-sand/40 border border-sand-dark text-[11px] text-ink-soft leading-relaxed">
            <strong className="text-forest block mb-1">🛡️ Verified Information Guarantee</strong>
            To protect our farmers and partners from impersonation, Agro AI only communicates through our verified email addresses (<code>{OFFICIAL_COMPANY_EMAIL}</code> and <code>{CEO_EMAIL}</code>) and official website at <a href="https://www.agroai.live" target="_blank" rel="noreferrer" className="text-forest underline font-semibold">https://www.agroai.live</a>.
          </div>

        </div>
      </div>
    </div>
  );
}
