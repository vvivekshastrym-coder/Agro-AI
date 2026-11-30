import React, { useEffect, useState } from 'react';
import {
  Mail,
  Inbox,
  Clock,
  CheckCircle2,
  AlertCircle,
  ShieldAlert,
  Search,
  RefreshCw,
  FileDown,
  Building,
  Phone,
  Tag,
  X,
  Send,
  MessageSquare,
  User,
  ShieldCheck,
  ExternalLink,
} from 'lucide-react';
import { adminFetch } from '../lib/api';

interface ContactSubmission {
  id: string;
  submission_reference: string;
  full_name: string;
  email: string;
  phone?: string;
  organization?: string;
  enquiry_category: string;
  subject: string;
  message: string;
  privacy_consent: boolean;
  status: 'new' | 'open' | 'in_progress' | 'responded' | 'resolved' | 'spam';
  priority: 'low' | 'medium' | 'high' | 'urgent';
  assigned_admin_id?: string;
  source: string;
  created_at?: string;
  updated_at?: string;
  email_delivery_status?: string;
  internal_notes?: Array<{ id: string; admin_name: string; note: string; created_at: string }>;
  response_history?: Array<{ channel: string; responder: string; summary: string; timestamp: string }>;
}

interface StatsData {
  total: number;
  new: number;
  in_progress: number;
  responded: number;
  resolved: number;
  spam: number;
  by_category: Record<string, number>;
  company_email: string;
  ceo_email: string;
}

export const ContactSubmissionsCenter: React.FC = () => {
  const [submissions, setSubmissions] = useState<ContactSubmission[]>([]);
  const [stats, setStats] = useState<StatsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  // Filters
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');

  // Selected for detail view
  const [selectedSub, setSelectedSub] = useState<ContactSubmission | null>(null);
  const [newNote, setNewNote] = useState('');
  const [addingNote, setAddingNote] = useState(false);

  // Response form
  const [responseChannel, setResponseChannel] = useState('email');
  const [responseSummary, setResponseSummary] = useState('');
  const [recordingResponse, setRecordingResponse] = useState(false);

  const fetchStats = async () => {
    try {
      const res = await adminFetch('/api/contact/admin/stats');
      if (res.ok) {
        const data = await res.json();
        setStats(data);
      }
    } catch (e) {
      console.error('Failed to load contact stats', e);
    }
  };

  const fetchSubmissions = async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (statusFilter) params.set('status', statusFilter);
      if (categoryFilter) params.set('category', categoryFilter);
      if (search) params.set('search', search);
      params.set('limit', '50');

      const res = await adminFetch(`/api/contact/admin/submissions?${params.toString()}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}: Failed to load submissions`);
      const data = await res.json();
      setSubmissions(data.items || []);
    } catch (err: any) {
      setError(err.message || 'Error loading contact submissions');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchStats();
    fetchSubmissions();
  }, [statusFilter, categoryFilter]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    fetchSubmissions();
  };

  const handleStatusChange = async (submissionId: string, newStatus: string) => {
    try {
      const res = await adminFetch(`/api/contact/admin/submissions/${submissionId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: newStatus }),
      });
      if (!res.ok) throw new Error('Status update failed');
      const updated = await res.json();
      setSubmissions((prev) => prev.map((s) => (s.id === submissionId ? updated : s)));
      if (selectedSub?.id === submissionId) {
        setSelectedSub(updated);
      }
      setActionSuccess(`Status updated to ${newStatus}`);
      fetchStats();
      setTimeout(() => setActionSuccess(null), 3500);
    } catch (e: any) {
      setError(e.message || 'Failed to update status');
    }
  };

  const handlePriorityChange = async (submissionId: string, newPriority: string) => {
    try {
      const res = await adminFetch(`/api/contact/admin/submissions/${submissionId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ priority: newPriority }),
      });
      if (!res.ok) throw new Error('Priority update failed');
      const updated = await res.json();
      setSubmissions((prev) => prev.map((s) => (s.id === submissionId ? updated : s)));
      if (selectedSub?.id === submissionId) {
        setSelectedSub(updated);
      }
      setActionSuccess(`Priority changed to ${newPriority}`);
      setTimeout(() => setActionSuccess(null), 3500);
    } catch (e: any) {
      setError(e.message || 'Failed to update priority');
    }
  };

  const handleAddNote = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSub || !newNote.trim()) return;
    setAddingNote(true);
    try {
      const res = await adminFetch(`/api/contact/admin/submissions/${selectedSub.id}/notes`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ note: newNote }),
      });
      if (!res.ok) throw new Error('Failed to append note');
      const data = await res.json();
      const updatedSub = { ...selectedSub, internal_notes: data.notes };
      setSelectedSub(updatedSub);
      setSubmissions((prev) => prev.map((s) => (s.id === selectedSub.id ? updatedSub : s)));
      setNewNote('');
      setActionSuccess('Internal note added.');
      setTimeout(() => setActionSuccess(null), 3000);
    } catch (e: any) {
      setError(e.message || 'Could not add note');
    } finally {
      setAddingNote(false);
    }
  };

  const handleRecordResponse = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSub || !responseSummary.trim()) return;
    setRecordingResponse(true);
    try {
      const res = await adminFetch(`/api/contact/admin/submissions/${selectedSub.id}/respond`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ channel: responseChannel, summary: responseSummary }),
      });
      if (!res.ok) throw new Error('Failed to record response');
      const data = await res.json();
      const updatedSub: ContactSubmission = {
        ...selectedSub,
        status: data.status,
        response_history: data.response_history,
      };
      setSelectedSub(updatedSub);
      setSubmissions((prev) => prev.map((s) => (s.id === selectedSub.id ? updatedSub : s)));
      setResponseSummary('');
      setActionSuccess('Official response recorded and status updated.');
      fetchStats();
      setTimeout(() => setActionSuccess(null), 3000);
    } catch (e: any) {
      setError(e.message || 'Could not record response');
    } finally {
      setRecordingResponse(false);
    }
  };

  const handleExportCSV = () => {
    if (!submissions.length) return;
    const headers = ['Reference', 'Date', 'Category', 'Priority', 'Status', 'Name', 'Email', 'Phone', 'Organization', 'Subject', 'Message'];
    const rows = submissions.map((s) => [
      s.submission_reference,
      s.created_at || '',
      s.enquiry_category,
      s.priority,
      s.status,
      `"${s.full_name.replace(/"/g, '""')}"`,
      s.email,
      s.phone || '',
      `"${(s.organization || '').replace(/"/g, '""')}"`,
      `"${s.subject.replace(/"/g, '""')}"`,
      `"${s.message.replace(/"/g, '""')}"`,
    ]);
    const csvContent = 'data:text/csv;charset=utf-8,' + [headers.join(','), ...rows.map((e) => e.join(','))].join('\n');
    const encodedUri = encodeURI(csvContent);
    const link = document.createElement('a');
    link.setAttribute('href', encodedUri);
    link.setAttribute('download', `agro_ai_contact_submissions_${new Date().toISOString().slice(0, 10)}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const statusBadge = (st: string) => {
    switch (st) {
      case 'new':
        return <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold bg-blue-100 text-blue-800 border border-blue-200">New</span>;
      case 'in_progress':
        return <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-100 text-amber-800 border border-amber-200">In Progress</span>;
      case 'responded':
        return <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold bg-purple-100 text-purple-800 border border-purple-200">Responded</span>;
      case 'resolved':
        return <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-800 border border-emerald-200">Resolved</span>;
      case 'spam':
        return <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold bg-red-100 text-red-800 border border-red-200">Spam</span>;
      default:
        return <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-gray-100 text-gray-700">{st}</span>;
    }
  };

  const priorityBadge = (pr: string) => {
    switch (pr) {
      case 'urgent':
        return <span className="text-[11px] font-bold uppercase text-red-600 bg-red-50 px-2 py-0.5 rounded border border-red-200">Urgent</span>;
      case 'high':
        return <span className="text-[11px] font-semibold uppercase text-amber-700 bg-amber-50 px-2 py-0.5 rounded border border-amber-200">High</span>;
      case 'medium':
        return <span className="text-[11px] font-medium text-slate-700 bg-slate-100 px-2 py-0.5 rounded">Medium</span>;
      default:
        return <span className="text-[11px] text-slate-500 bg-slate-50 px-2 py-0.5 rounded">Low</span>;
    }
  };

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-16">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-slate-200 pb-5">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight flex items-center gap-2.5">
            <Mail className="h-7 w-7 text-emerald-700" />
            Contact &amp; Leadership Inquiries
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Enterprise contact management for farmer assistance, business partnerships, drone operations, and CEO correspondence.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            onClick={() => { fetchStats(); fetchSubmissions(); }}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 shadow-sm transition"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
          <button
            onClick={handleExportCSV}
            disabled={!submissions.length}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-emerald-800 bg-emerald-50 border border-emerald-200 rounded-lg hover:bg-emerald-100 transition shadow-sm disabled:opacity-50"
          >
            <FileDown className="h-4 w-4" />
            Export CSV
          </button>
        </div>
      </div>

      {/* Official Routing Notice Banner */}
      <div className="bg-gradient-to-r from-emerald-900 via-[#1B4332] to-[#2D6A4F] text-white rounded-xl p-4 sm:p-5 shadow-sm border border-emerald-700">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <span className="text-xs font-semibold uppercase tracking-wider bg-emerald-700/80 px-2.5 py-0.5 rounded-full text-emerald-100">
                Official Contact Channels
              </span>
            </div>
            <p className="text-xs sm:text-sm text-emerald-100 leading-relaxed">
              Public enquiries route to <strong>{stats?.company_email || 'agroai2050@gmail.com'}</strong>. Strategic &amp; investor enquiries are flagged for CEO correspondence under <strong>Vivek Shastry M</strong> (<strong>{stats?.ceo_email || 'vvivekshastrym@gmail.com'}</strong>).
            </p>
          </div>
          <div className="flex items-center gap-3 text-xs bg-black/20 p-2.5 rounded-lg border border-white/10 shrink-0">
            <div>
              <span className="text-emerald-300 block font-medium">Company Official:</span>
              <code className="text-white font-mono">{stats?.company_email || 'agroai2050@gmail.com'}</code>
            </div>
            <div className="h-8 w-[1px] bg-white/20 mx-1"></div>
            <div>
              <span className="text-emerald-300 block font-medium">CEO Correspondence:</span>
              <code className="text-white font-mono">{stats?.ceo_email || 'vvivekshastrym@gmail.com'}</code>
            </div>
          </div>
        </div>
      </div>

      {/* Alerts */}
      {error && (
        <div className="p-4 bg-red-50 border border-red-200 rounded-xl flex items-start gap-3 text-sm text-red-800">
          <AlertCircle className="h-5 w-5 text-red-600 mt-0.5 shrink-0" />
          <div className="flex-1">{error}</div>
          <button onClick={() => setError(null)} className="text-red-500 hover:text-red-700"><X size={16} /></button>
        </div>
      )}
      {actionSuccess && (
        <div className="p-4 bg-emerald-50 border border-emerald-200 rounded-xl flex items-start gap-3 text-sm text-emerald-800">
          <CheckCircle2 className="h-5 w-5 text-emerald-600 mt-0.5 shrink-0" />
          <div className="flex-1 font-medium">{actionSuccess}</div>
          <button onClick={() => setActionSuccess(null)} className="text-emerald-500 hover:text-emerald-700"><X size={16} /></button>
        </div>
      )}

      {/* Stats Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 sm:gap-4">
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>Total Inquiries</span>
            <Inbox className="h-4 w-4 text-slate-400" />
          </div>
          <p className="text-2xl font-bold text-slate-900 mt-2">{stats?.total ?? '—'}</p>
        </div>
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between text-blue-600 text-xs font-medium">
            <span>New (Action Req.)</span>
            <AlertCircle className="h-4 w-4 text-blue-500" />
          </div>
          <p className="text-2xl font-bold text-blue-700 mt-2">{stats?.new ?? '—'}</p>
        </div>
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between text-amber-600 text-xs font-medium">
            <span>In Progress</span>
            <Clock className="h-4 w-4 text-amber-500" />
          </div>
          <p className="text-2xl font-bold text-amber-700 mt-2">{stats?.in_progress ?? '—'}</p>
        </div>
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between text-purple-600 text-xs font-medium">
            <span>Responded</span>
            <Send className="h-4 w-4 text-purple-500" />
          </div>
          <p className="text-2xl font-bold text-purple-700 mt-2">{stats?.responded ?? '—'}</p>
        </div>
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between text-emerald-600 text-xs font-medium">
            <span>Resolved</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-500" />
          </div>
          <p className="text-2xl font-bold text-emerald-700 mt-2">{stats?.resolved ?? '—'}</p>
        </div>
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between text-red-600 text-xs font-medium">
            <span>Spam Blocked</span>
            <ShieldAlert className="h-4 w-4 text-red-500" />
          </div>
          <p className="text-2xl font-bold text-red-700 mt-2">{stats?.spam ?? '—'}</p>
        </div>
      </div>

      {/* Filter and Search Bar */}
      <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm flex flex-col md:flex-row gap-3 items-stretch md:items-center justify-between">
        <form onSubmit={handleSearchSubmit} className="relative flex-1">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            placeholder="Search by name, email, subject, or reference (e.g. AGRO-CN-...)..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-4 py-2 border border-slate-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-emerald-600 focus:border-transparent"
          />
        </form>

        <div className="flex items-center gap-2.5 flex-wrap">
          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            aria-label="Filter by enquiry category"
            className="px-3 py-2 border border-slate-200 rounded-lg text-sm bg-white text-slate-700 focus:outline-none focus:ring-2 focus:ring-emerald-600"
          >
            <option value="">All Categories</option>
            <option value="General Enquiry">General Enquiry</option>
            <option value="Farmer Support">Farmer Support</option>
            <option value="Business Partnership">Business Partnership</option>
            <option value="Investor Enquiry">Investor Enquiry</option>
            <option value="Drone Services Partnership">Drone Services</option>
            <option value="Technology Collaboration">Tech Collaboration</option>
            <option value="Media and Press">Media &amp; Press</option>
            <option value="Other">Other</option>
          </select>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter by enquiry status"
            className="px-3 py-2 border border-slate-200 rounded-lg text-sm bg-white text-slate-700 focus:outline-none focus:ring-2 focus:ring-emerald-600"
          >
            <option value="">All Statuses</option>
            <option value="new">New</option>
            <option value="in_progress">In Progress</option>
            <option value="responded">Responded</option>
            <option value="resolved">Resolved</option>
            <option value="spam">Spam</option>
          </select>
        </div>
      </div>

      {/* Submissions Table & Master Detail */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        {loading ? (
          <div className="p-12 text-center text-slate-500 text-sm">
            <RefreshCw className="h-6 w-6 animate-spin mx-auto text-emerald-600 mb-2" />
            Loading contact submissions...
          </div>
        ) : submissions.length === 0 ? (
          <div className="p-12 text-center">
            <Inbox className="h-10 w-10 text-slate-300 mx-auto mb-3" />
            <p className="text-sm font-medium text-slate-700">No contact submissions found</p>
            <p className="text-xs text-slate-500 mt-1">Try adjusting your search query or filter settings.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs sm:text-sm">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold uppercase text-[11px] tracking-wider">
                  <th className="py-3 px-4">Ref &amp; Date</th>
                  <th className="py-3 px-4">Submitter</th>
                  <th className="py-3 px-4">Category</th>
                  <th className="py-3 px-4">Subject</th>
                  <th className="py-3 px-4">Priority</th>
                  <th className="py-3 px-4">Status</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {submissions.map((sub) => (
                  <tr
                    key={sub.id}
                    className={`hover:bg-slate-50 transition cursor-pointer ${selectedSub?.id === sub.id ? 'bg-emerald-50/50' : ''}`}
                    onClick={() => setSelectedSub(sub)}
                  >
                    <td className="py-3.5 px-4 font-mono font-medium text-slate-900 whitespace-nowrap">
                      <div>{sub.submission_reference}</div>
                      <span className="text-[11px] font-sans text-slate-400">
                        {sub.created_at ? new Date(sub.created_at).toLocaleDateString() : '—'}
                      </span>
                    </td>
                    <td className="py-3.5 px-4">
                      <div className="font-medium text-slate-900">{sub.full_name}</div>
                      <div className="text-xs text-slate-500">{sub.email}</div>
                      {sub.organization && (
                        <div className="text-[11px] text-emerald-800 font-medium">{sub.organization}</div>
                      )}
                    </td>
                    <td className="py-3.5 px-4 whitespace-nowrap">
                      <span className="px-2 py-0.5 rounded text-xs font-medium bg-slate-100 text-slate-800 border border-slate-200">
                        {sub.enquiry_category}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 max-w-xs">
                      <div className="font-medium text-slate-900 truncate">{sub.subject}</div>
                      <div className="text-xs text-slate-500 truncate">{sub.message}</div>
                    </td>
                    <td className="py-3.5 px-4 whitespace-nowrap">
                      {priorityBadge(sub.priority)}
                    </td>
                    <td className="py-3.5 px-4 whitespace-nowrap">
                      {statusBadge(sub.status)}
                    </td>
                    <td className="py-3.5 px-4 text-right whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                      <button
                        onClick={() => setSelectedSub(sub)}
                        className="px-2.5 py-1 text-xs font-medium text-emerald-700 bg-emerald-50 hover:bg-emerald-100 rounded border border-emerald-200 transition"
                      >
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Detail Modal / Drawer */}
      {selectedSub && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm flex justify-end">
          <div className="bg-white w-full max-w-2xl h-full shadow-2xl overflow-y-auto flex flex-col">
            {/* Header */}
            <div className="p-5 border-b border-slate-200 flex items-center justify-between bg-slate-50 sticky top-0 z-10">
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-mono font-bold text-slate-900 text-sm">{selectedSub.submission_reference}</span>
                  {statusBadge(selectedSub.status)}
                  {priorityBadge(selectedSub.priority)}
                </div>
                <h3 className="text-base font-semibold text-slate-900 mt-1">{selectedSub.subject}</h3>
              </div>
              <button
                onClick={() => setSelectedSub(null)}
                className="p-1.5 text-slate-400 hover:text-slate-700 rounded-lg hover:bg-slate-200 transition"
              >
                <X size={20} />
              </button>
            </div>

            <div className="p-6 space-y-6 flex-1">
              {/* Submitter Info Grid */}
              <div className="bg-slate-50 p-4 rounded-xl border border-slate-200 grid grid-cols-2 gap-4 text-xs sm:text-sm">
                <div>
                  <span className="text-slate-400 block text-xs">Full Name</span>
                  <span className="font-semibold text-slate-900 flex items-center gap-1.5 mt-0.5">
                    <User size={14} className="text-slate-500" />
                    {selectedSub.full_name}
                  </span>
                </div>
                <div>
                  <span className="text-slate-400 block text-xs">Email Address</span>
                  <a
                    href={`mailto:${selectedSub.email}?subject=RE: ${encodeURIComponent(selectedSub.subject)} [${selectedSub.submission_reference}]`}
                    className="font-medium text-emerald-700 hover:underline flex items-center gap-1.5 mt-0.5"
                  >
                    <Mail size={14} />
                    {selectedSub.email}
                    <ExternalLink size={12} />
                  </a>
                </div>
                <div>
                  <span className="text-slate-400 block text-xs">Phone</span>
                  <span className="font-medium text-slate-800 flex items-center gap-1.5 mt-0.5">
                    <Phone size={14} className="text-slate-500" />
                    {selectedSub.phone ? (
                      <a href={`tel:${selectedSub.phone}`} className="hover:underline">{selectedSub.phone}</a>
                    ) : (
                      'None'
                    )}
                  </span>
                </div>
                <div>
                  <span className="text-slate-400 block text-xs">Organization</span>
                  <span className="font-medium text-slate-800 flex items-center gap-1.5 mt-0.5">
                    <Building size={14} className="text-slate-500" />
                    {selectedSub.organization || 'None'}
                  </span>
                </div>
                <div>
                  <span className="text-slate-400 block text-xs">Category</span>
                  <span className="font-medium text-slate-900 mt-0.5 block">{selectedSub.enquiry_category}</span>
                </div>
                <div>
                  <span className="text-slate-400 block text-xs">Received</span>
                  <span className="text-slate-700 mt-0.5 block">
                    {selectedSub.created_at ? new Date(selectedSub.created_at).toLocaleString() : '—'}
                  </span>
                </div>
              </div>

              {/* Message Content */}
              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">Message Content</h4>
                <div className="bg-white p-4 rounded-xl border border-slate-200 text-slate-800 text-sm whitespace-pre-wrap leading-relaxed shadow-inner">
                  {selectedSub.message}
                </div>
              </div>

              {/* Lifecycle and Priority Controls */}
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-semibold uppercase text-slate-500 mb-1.5">Lifecycle Status</label>
                  <select
                    value={selectedSub.status}
                    onChange={(e) => handleStatusChange(selectedSub.id, e.target.value)}
                    className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm bg-white font-medium focus:ring-2 focus:ring-emerald-600"
                  >
                    <option value="new">New</option>
                    <option value="in_progress">In Progress</option>
                    <option value="responded">Responded</option>
                    <option value="resolved">Resolved</option>
                    <option value="spam">Flag as Spam</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold uppercase text-slate-500 mb-1.5">Priority</label>
                  <select
                    value={selectedSub.priority}
                    onChange={(e) => handlePriorityChange(selectedSub.id, e.target.value)}
                    className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm bg-white font-medium focus:ring-2 focus:ring-emerald-600"
                  >
                    <option value="low">Low</option>
                    <option value="medium">Medium</option>
                    <option value="high">High</option>
                    <option value="urgent">Urgent</option>
                  </select>
                </div>
              </div>

              {/* Record Official Response Form */}
              <div className="border border-slate-200 rounded-xl p-4 bg-slate-50/50">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-700 mb-2 flex items-center gap-1.5">
                  <Send size={14} className="text-emerald-600" />
                  Log Outbound Response
                </h4>
                <form onSubmit={handleRecordResponse} className="space-y-3">
                  <div className="flex gap-2">
                    <select
                      value={responseChannel}
                      onChange={(e) => setResponseChannel(e.target.value)}
                      className="px-2.5 py-1.5 text-xs border border-slate-300 rounded-md bg-white"
                    >
                      <option value="email">Direct Email</option>
                      <option value="phone">Phone Call</option>
                      <option value="meeting">Video / In-Person</option>
                    </select>
                  </div>
                  <textarea
                    rows={2}
                    placeholder="Summary of response sent to user (e.g., Scheduled briefing call for partnership discussion)..."
                    value={responseSummary}
                    onChange={(e) => setResponseSummary(e.target.value)}
                    className="w-full p-2.5 border border-slate-300 rounded-lg text-xs focus:ring-2 focus:ring-emerald-600"
                  />
                  <button
                    type="submit"
                    disabled={recordingResponse || !responseSummary.trim()}
                    className="px-3.5 py-1.5 bg-emerald-700 hover:bg-emerald-800 text-white rounded-lg text-xs font-medium transition disabled:opacity-50"
                  >
                    {recordingResponse ? 'Saving...' : 'Record Response'}
                  </button>
                </form>

                {/* Response History Timeline */}
                {selectedSub.response_history && selectedSub.response_history.length > 0 && (
                  <div className="mt-4 pt-4 border-t border-slate-200 space-y-2">
                    <span className="text-[11px] font-semibold text-slate-500 uppercase">Response Log ({selectedSub.response_history.length})</span>
                    {selectedSub.response_history.map((rh, idx) => (
                      <div key={idx} className="bg-white p-2.5 rounded-lg border border-slate-200 text-xs">
                        <div className="flex justify-between items-center text-slate-500 mb-1">
                          <span className="font-semibold text-slate-800 capitalize">{rh.channel} by {rh.responder}</span>
                          <span className="text-[10px]">{new Date(rh.timestamp).toLocaleString()}</span>
                        </div>
                        <p className="text-slate-700">{rh.summary}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Private Internal Notes */}
              <div className="border border-slate-200 rounded-xl p-4 bg-slate-50/50">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-700 mb-2 flex items-center gap-1.5">
                  <MessageSquare size={14} className="text-slate-600" />
                  Private Internal Notes (Staff only)
                </h4>
                <form onSubmit={handleAddNote} className="space-y-2">
                  <textarea
                    rows={2}
                    placeholder="Add an internal observation, review note, or background info..."
                    value={newNote}
                    onChange={(e) => setNewNote(e.target.value)}
                    className="w-full p-2.5 border border-slate-300 rounded-lg text-xs focus:ring-2 focus:ring-emerald-600"
                  />
                  <button
                    type="submit"
                    disabled={addingNote || !newNote.trim()}
                    className="px-3.5 py-1.5 bg-slate-800 hover:bg-slate-900 text-white rounded-lg text-xs font-medium transition disabled:opacity-50"
                  >
                    {addingNote ? 'Saving note...' : 'Add Note'}
                  </button>
                </form>

                {selectedSub.internal_notes && selectedSub.internal_notes.length > 0 && (
                  <div className="mt-4 pt-3 border-t border-slate-200 space-y-2">
                    {selectedSub.internal_notes.map((note) => (
                      <div key={note.id} className="bg-amber-50/70 border border-amber-200/80 p-2.5 rounded-lg text-xs">
                        <div className="flex justify-between items-center text-amber-900 mb-0.5">
                          <span className="font-semibold">{note.admin_name}</span>
                          <span className="text-[10px] text-amber-700">
                            {new Date(note.created_at).toLocaleString()}
                          </span>
                        </div>
                        <p className="text-slate-800">{note.note}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
