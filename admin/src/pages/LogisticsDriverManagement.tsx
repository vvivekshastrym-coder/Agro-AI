import React, { useEffect, useState } from 'react';
import {
  Truck,
  Building2,
  Users,
  CheckCircle2,
  XCircle,
  Clock,
  ShieldAlert,
  Search,
  RefreshCw,
  FileText,
  X,
  ExternalLink,
} from 'lucide-react';
import { adminFetch } from '../lib/api';

/** Opens a private partner document via a 5-minute signed link (documents are never public). */
const PrivateDocLink: React.FC<{ docRef?: string | null; className?: string; children: React.ReactNode }> = ({ docRef, className, children }) => {
  if (!docRef) return null;
  if (!docRef.startsWith('private:')) {
    return <span className="text-slate-400" title="Uploaded before private storage; ask the partner to re-upload">{children} (re-upload needed)</span>;
  }
  const open = async (e: React.MouseEvent) => {
    e.preventDefault();
    const win = window.open('', '_blank', 'noopener');
    try {
      const res = await adminFetch(`/api/logistics/admin/document-link?ref=${encodeURIComponent(docRef)}`);
      const data = await res.json();
      if (!res.ok || !data.url) throw new Error('unavailable');
      if (win) win.location.href = data.url; else window.open(data.url, '_blank', 'noopener');
    } catch {
      if (win) win.close();
      alert('Could not open the document right now.');
    }
  };
  return <a href="#" onClick={open} className={className}>{children}</a>;
};


type ViewMode = 'applications' | 'fleet_vehicles' | 'company_drivers';

export const LogisticsDriverManagement: React.FC = () => {
  const [viewMode, setViewMode] = useState<ViewMode>('applications');
  const [partnerTypeFilter, setPartnerTypeFilter] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [search, setSearch] = useState<string>('');
  const [loading, setLoading] = useState(false);
  const [metrics, setMetrics] = useState<any>({});
  const [applications, setApplications] = useState<any[]>([]);
  const [fleetVehicles, setFleetVehicles] = useState<any[]>([]);
  const [companyDrivers, setCompanyDrivers] = useState<any[]>([]);
  const [selectedApp, setSelectedApp] = useState<any>(null);
  const [actionNotes, setActionNotes] = useState('');
  const [errorMsg, setErrorMsg] = useState('');

  const loadData = async () => {
    setLoading(true);
    setErrorMsg('');
    try {
      const params = new URLSearchParams();
      if (partnerTypeFilter) params.set('partner_type', partnerTypeFilter);
      if (statusFilter) params.set('status', statusFilter);
      if (search.trim()) params.set('search', search.trim());

      const res = await adminFetch(`/api/logistics/admin/applications?${params.toString()}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Failed to load logistics applications');
      setMetrics(data.metrics || {});
      setApplications(data.items || []);

      if (viewMode === 'fleet_vehicles') {
        const vParams = new URLSearchParams();
        if (statusFilter && statusFilter !== 'pending_all') vParams.set('status', statusFilter);
        const vRes = await adminFetch(`/api/logistics/admin/fleet-vehicles?${vParams.toString()}`);
        const vData = await vRes.json();
        setFleetVehicles(vData.items || []);
      } else if (viewMode === 'company_drivers') {
        const dParams = new URLSearchParams();
        if (statusFilter && statusFilter !== 'pending_all') dParams.set('status', statusFilter);
        const dRes = await adminFetch(`/api/logistics/admin/company-drivers?${dParams.toString()}`);
        const dData = await dRes.json();
        setCompanyDrivers(dData.items || []);
      }
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to load data');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [viewMode, partnerTypeFilter, statusFilter]);

  const openDetail = async (appId: string) => {
    try {
      const res = await adminFetch(`/api/logistics/admin/applications/${encodeURIComponent(appId)}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Failed to fetch details');
      setSelectedApp(data);
      setActionNotes('');
    } catch (err: any) {
      setErrorMsg(err.message);
    }
  };

  const handleAppDecision = async (appId: string, action: 'approve' | 'reject' | 'request-docs' | 'suspend') => {
    const reason = actionNotes.trim();
    if ((action === 'reject' || action === 'suspend' || action === 'request-docs') && !reason) {
      alert('Please enter a reason or notes in the box before proceeding.');
      return;
    }
    try {
      const res = await adminFetch(`/api/logistics/admin/applications/${encodeURIComponent(appId)}/${action}`, {
        method: 'POST',
        body: JSON.stringify({ reason, notes: reason }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Action failed');
      await openDetail(appId);
      await loadData();
    } catch (err: any) {
      alert(err.message);
    }
  };

  const handleVehicleDecision = async (vehicleId: string, decision: 'approve' | 'reject' | 'suspend') => {
    const reason = decision === 'approve' ? undefined : prompt(`Enter reason to ${decision} vehicle:`) || 'Verification failed';
    try {
      const res = await adminFetch(`/api/logistics/admin/vehicles/${encodeURIComponent(vehicleId)}/decision`, {
        method: 'POST',
        body: JSON.stringify({ decision, reason }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Vehicle decision failed');
      if (selectedApp) await openDetail(selectedApp.application_id);
      await loadData();
    } catch (err: any) {
      alert(err.message);
    }
  };

  const handleCompanyDriverDecision = async (driverId: string, decision: 'approve' | 'reject' | 'suspend') => {
    const reason = decision === 'approve' ? undefined : prompt(`Enter reason to ${decision} driver:`) || 'Verification failed';
    try {
      const res = await adminFetch(`/api/logistics/admin/company-drivers/${encodeURIComponent(driverId)}/decision`, {
        method: 'POST',
        body: JSON.stringify({ decision, reason }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Driver decision failed');
      if (selectedApp) await openDetail(selectedApp.application_id);
      await loadData();
    } catch (err: any) {
      alert(err.message);
    }
  };

  const statusBadge = (st: string) => {
    const map: Record<string, string> = {
      approved: 'bg-emerald-100 text-emerald-800',
      pending: 'bg-amber-100 text-amber-800',
      under_review: 'bg-blue-100 text-blue-800',
      documents_required: 'bg-orange-100 text-orange-800',
      rejected: 'bg-red-100 text-red-800',
      suspended: 'bg-gray-200 text-gray-800',
    };
    return (
      <span className={`px-2.5 py-0.5 rounded-full text-xs font-semibold uppercase ${map[st] || 'bg-gray-100 text-gray-700'}`}>
        {st.replace('_', ' ')}
      </span>
    );
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-[#1B4332]">Logistics Partners &amp; Fleet Verification</h1>
          <p className="text-sm text-gray-600">
            Verify Individual Drivers, Transport Companies, Fleet Vehicles, and Company Drivers before unlocking bookings.
          </p>
        </div>
        <button
          onClick={loadData}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#1B4332] text-white text-sm font-semibold hover:bg-[#2D6A4F]"
        >
          <RefreshCw size={15} className={loading ? 'animate-spin' : ''} /> Refresh
        </button>
      </div>

      {/* Metrics Cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-5 gap-3">
        <div className="bg-white p-4 rounded-xl border border-[#E5E0D5]">
          <div className="text-xs text-gray-500 font-semibold">Individual Drivers</div>
          <div className="text-2xl font-bold text-[#1B4332] mt-1">{metrics.individual_drivers ?? 0}</div>
        </div>
        <div className="bg-white p-4 rounded-xl border border-[#E5E0D5]">
          <div className="text-xs text-gray-500 font-semibold">Transport Companies</div>
          <div className="text-2xl font-bold text-[#1B4332] mt-1">{metrics.transport_companies ?? 0}</div>
        </div>
        <div className="bg-white p-4 rounded-xl border border-[#E5E0D5]">
          <div className="text-xs text-gray-500 font-semibold">Pending Review</div>
          <div className="text-2xl font-bold text-amber-600 mt-1">{metrics.pending_applications ?? 0}</div>
        </div>
        <div className="bg-white p-4 rounded-xl border border-[#E5E0D5]">
          <div className="text-xs text-gray-500 font-semibold">Approved Partners</div>
          <div className="text-2xl font-bold text-emerald-700 mt-1">{metrics.approved_partners ?? 0}</div>
        </div>
        <div className="bg-white p-4 rounded-xl border border-[#E5E0D5]">
          <div className="text-xs text-gray-500 font-semibold">Fleet Vehicles / Drivers</div>
          <div className="text-2xl font-bold text-[#1B4332] mt-1">
            {metrics.company_fleet_vehicles ?? 0} / {metrics.company_drivers ?? 0}
          </div>
        </div>
      </div>

      {/* Primary Filter Bar */}
      <div className="bg-white p-4 rounded-xl border border-[#E5E0D5] space-y-3">
        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => { setViewMode('applications'); setPartnerTypeFilter(''); }}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${viewMode === 'applications' && !partnerTypeFilter ? 'bg-[#1B4332] text-white' : 'bg-gray-100 text-gray-700'}`}
          >
            All Partners
          </button>
          <button
            onClick={() => { setViewMode('applications'); setPartnerTypeFilter('individual'); }}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold inline-flex items-center gap-1 ${viewMode === 'applications' && partnerTypeFilter === 'individual' ? 'bg-[#1B4332] text-white' : 'bg-gray-100 text-gray-700'}`}
          >
            <Truck size={14} /> Individual Drivers
          </button>
          <button
            onClick={() => { setViewMode('applications'); setPartnerTypeFilter('company'); }}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold inline-flex items-center gap-1 ${viewMode === 'applications' && partnerTypeFilter === 'company' ? 'bg-[#1B4332] text-white' : 'bg-gray-100 text-gray-700'}`}
          >
            <Building2 size={14} /> Transport Companies
          </button>
          <button
            onClick={() => setViewMode('fleet_vehicles')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${viewMode === 'fleet_vehicles' ? 'bg-[#1B4332] text-white' : 'bg-gray-100 text-gray-700'}`}
          >
            Company Fleet Vehicles
          </button>
          <button
            onClick={() => setViewMode('company_drivers')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold inline-flex items-center gap-1 ${viewMode === 'company_drivers' ? 'bg-[#1B4332] text-white' : 'bg-gray-100 text-gray-700'}`}
          >
            <Users size={14} /> Company Drivers
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap gap-2">
            {[
              { id: '', label: 'All Statuses' },
              { id: 'pending_all', label: 'Pending Applications' },
              { id: 'approved', label: 'Approved Partners' },
              { id: 'rejected', label: 'Rejected Applications' },
              { id: 'suspended', label: 'Suspended Partners' },
            ].map((st) => (
              <button
                key={st.id}
                onClick={() => setStatusFilter(st.id)}
                className={`px-3 py-1 rounded-full text-xs font-semibold border ${statusFilter === st.id ? 'bg-[#D8F3DC] border-[#2D6A4F] text-[#1B4332]' : 'bg-white border-gray-200 text-gray-600'}`}
              >
                {st.label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2">
            <div className="relative">
              <Search size={14} className="absolute left-3 top-2.5 text-gray-400" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && loadData()}
                placeholder="Search ID, name, mobile, district..."
                className="pl-8 pr-3 py-1.5 text-sm border border-gray-200 rounded-lg focus:outline-none focus:border-[#2D6A4F]"
              />
            </div>
            <button onClick={loadData} className="px-3 py-1.5 text-xs font-semibold bg-gray-100 rounded-lg hover:bg-gray-200">
              Search
            </button>
          </div>
        </div>
      </div>

      {errorMsg && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-red-700 text-sm">{errorMsg}</div>
      )}

      {/* Table Views */}
      {viewMode === 'applications' && (
        <div className="bg-white rounded-xl border border-[#E5E0D5] overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-[#FAF8F5] text-xs uppercase text-gray-500 border-b border-[#E5E0D5]">
              <tr>
                <th className="px-4 py-3">Application ID</th>
                <th className="px-4 py-3">Type</th>
                <th className="px-4 py-3">Partner / Company</th>
                <th className="px-4 py-3">Mobile</th>
                <th className="px-4 py-3">District</th>
                <th className="px-4 py-3">Fleet / Drivers</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {applications.map((a) => (
                <tr key={a.application_id} className="hover:bg-[#FAF8F5]">
                  <td className="px-4 py-3 font-mono text-xs font-semibold">{a.application_id}</td>
                  <td className="px-4 py-3 capitalize">{a.partner_type}</td>
                  <td className="px-4 py-3 font-semibold text-[#1B4332]">
                    {a.company_name || a.full_name}
                    {a.company_name && <div className="text-xs text-gray-500 font-normal">Owner: {a.full_name}</div>}
                  </td>
                  <td className="px-4 py-3">{a.mobile_number}</td>
                  <td className="px-4 py-3">{a.district}, {a.state}</td>
                  <td className="px-4 py-3">{a.vehicle_count} veh / {a.driver_count} drv</td>
                  <td className="px-4 py-3">{statusBadge(a.status)}</td>
                  <td className="px-4 py-3">
                    <button
                      onClick={() => openDetail(a.application_id)}
                      className="px-3 py-1 rounded-lg bg-[#1B4332] text-white text-xs font-semibold hover:bg-[#2D6A4F]"
                    >
                      Review
                    </button>
                  </td>
                </tr>
              ))}
              {applications.length === 0 && (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-gray-500">No applications found matching filters.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {viewMode === 'fleet_vehicles' && (
        <div className="bg-white rounded-xl border border-[#E5E0D5] overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-[#FAF8F5] text-xs uppercase text-gray-500 border-b border-[#E5E0D5]">
              <tr>
                <th className="px-4 py-3">Reg Number</th>
                <th className="px-4 py-3">Company</th>
                <th className="px-4 py-3">Category / Model</th>
                <th className="px-4 py-3">Capacity</th>
                <th className="px-4 py-3">Documents</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Decision</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {fleetVehicles.map((v) => (
                <tr key={v.id}>
                  <td className="px-4 py-3 font-mono font-semibold">{v.registration_number}</td>
                  <td className="px-4 py-3">{v.company_name || v.company_id}</td>
                  <td className="px-4 py-3">{v.vehicle_type} {v.model ? `(${v.model})` : ''}</td>
                  <td className="px-4 py-3">{v.capacity_tons} t</td>
                  <td className="px-4 py-3 space-x-2 text-xs">
                    {v.rc_document_url && <PrivateDocLink docRef={v.rc_document_url} className="text-emerald-700 underline">RC</PrivateDocLink>}
                    {v.insurance_document_url && <PrivateDocLink docRef={v.insurance_document_url} className="text-emerald-700 underline">Insurance</PrivateDocLink>}
                  </td>
                  <td className="px-4 py-3">{statusBadge(v.verification_status)}</td>
                  <td className="px-4 py-3 space-x-1">
                    <button onClick={() => handleVehicleDecision(v.id, 'approve')} className="px-2 py-1 text-xs bg-emerald-600 text-white rounded">Approve</button>
                    <button onClick={() => handleVehicleDecision(v.id, 'reject')} className="px-2 py-1 text-xs bg-red-600 text-white rounded">Reject</button>
                    <button onClick={() => handleVehicleDecision(v.id, 'suspend')} className="px-2 py-1 text-xs bg-gray-600 text-white rounded">Suspend</button>
                  </td>
                </tr>
              ))}
              {fleetVehicles.length === 0 && (
                <tr><td colSpan={7} className="px-4 py-8 text-center text-gray-500">No fleet vehicles found.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {viewMode === 'company_drivers' && (
        <div className="bg-white rounded-xl border border-[#E5E0D5] overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-[#FAF8F5] text-xs uppercase text-gray-500 border-b border-[#E5E0D5]">
              <tr>
                <th className="px-4 py-3">Driver Name</th>
                <th className="px-4 py-3">Company</th>
                <th className="px-4 py-3">Mobile</th>
                <th className="px-4 py-3">DL Number</th>
                <th className="px-4 py-3">Assigned Vehicle</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Decision</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {companyDrivers.map((d) => (
                <tr key={d.id}>
                  <td className="px-4 py-3 font-semibold">{d.full_name}</td>
                  <td className="px-4 py-3">{d.company_name || d.company_id}</td>
                  <td className="px-4 py-3">{d.mobile}</td>
                  <td className="px-4 py-3 font-mono text-xs">{d.driving_licence_number}</td>
                  <td className="px-4 py-3 font-mono text-xs">{d.assigned_vehicle_reg || 'Unassigned'}</td>
                  <td className="px-4 py-3">{statusBadge(d.verification_status)}</td>
                  <td className="px-4 py-3 space-x-1">
                    <button onClick={() => handleCompanyDriverDecision(d.id, 'approve')} className="px-2 py-1 text-xs bg-emerald-600 text-white rounded">Approve</button>
                    <button onClick={() => handleCompanyDriverDecision(d.id, 'reject')} className="px-2 py-1 text-xs bg-red-600 text-white rounded">Reject</button>
                    <button onClick={() => handleCompanyDriverDecision(d.id, 'suspend')} className="px-2 py-1 text-xs bg-gray-600 text-white rounded">Suspend</button>
                  </td>
                </tr>
              ))}
              {companyDrivers.length === 0 && (
                <tr><td colSpan={7} className="px-4 py-8 text-center text-gray-500">No company drivers found.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* Review Modal */}
      {selectedApp && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-4xl w-full max-h-[90vh] overflow-y-auto p-6 space-y-5">
            <div className="flex items-start justify-between">
              <div>
                <div className="text-xs font-mono text-gray-500">{selectedApp.application_id} · {selectedApp.partner_type.toUpperCase()}</div>
                <h2 className="text-xl font-bold text-[#1B4332]">
                  {selectedApp.company?.company_name || selectedApp.full_name}
                </h2>
                <div className="mt-1">{statusBadge(selectedApp.status)}</div>
              </div>
              <button onClick={() => setSelectedApp(null)} className="p-2 rounded-lg hover:bg-gray-100">
                <X size={20} />
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 bg-[#FAF8F5] p-4 rounded-xl text-sm">
              <div><strong>Contact Name:</strong> {selectedApp.full_name}</div>
              <div><strong>Mobile:</strong> {selectedApp.mobile_number}</div>
              <div><strong>Location:</strong> {selectedApp.district}, {selectedApp.state} {selectedApp.pincode || ''}</div>
              <div><strong>Email:</strong> {selectedApp.email || '—'}</div>
              {selectedApp.partner_type === 'individual' && (
                <>
                  <div><strong>Driving Licence:</strong> {selectedApp.personal_data?.driving_licence_number}</div>
                  <div><strong>DL Expiry:</strong> {selectedApp.personal_data?.licence_expiry || '—'}</div>
                  <div>
                    <strong>DL Document:</strong>{' '}
                    {selectedApp.documents_data?.dl_document_url ? (
                      <PrivateDocLink docRef={selectedApp.documents_data.dl_document_url} className="text-emerald-700 underline inline-flex items-center gap-1">
                        View DL <ExternalLink size={12} />
                      </PrivateDocLink>
                    ) : 'Not uploaded'}
                  </div>
                </>
              )}
              {selectedApp.company && (
                <>
                  <div><strong>Business Type:</strong> {selectedApp.company.business_type}</div>
                  <div><strong>GSTIN / PAN:</strong> {selectedApp.company.gstin || '—'} / {selectedApp.company.pan || '—'}</div>
                  <div><strong>Address:</strong> {selectedApp.company.address}</div>
                  <div>
                    <strong>Business Reg Doc:</strong>{' '}
                    {selectedApp.company.registration_doc_url ? (
                      <PrivateDocLink docRef={selectedApp.company.registration_doc_url} className="text-emerald-700 underline inline-flex items-center gap-1">
                        View Certificate <ExternalLink size={12} />
                      </PrivateDocLink>
                    ) : 'Not uploaded'}
                  </div>
                </>
              )}
            </div>

            {/* Individual Vehicles or Company Fleet Vehicles */}
            {(selectedApp.individual_vehicles || selectedApp.fleet_vehicles) && (
              <div>
                <h3 className="font-bold text-sm text-[#1B4332] mb-2">Registered Vehicles</h3>
                <div className="space-y-2">
                  {(selectedApp.individual_vehicles || selectedApp.fleet_vehicles).map((v: any) => (
                    <div key={v.id} className="flex flex-wrap items-center justify-between gap-2 p-3 border rounded-xl text-sm">
                      <div>
                        <span className="font-mono font-bold">{v.registration_number}</span> · {v.vehicle_type} ({v.capacity_tons} t)
                        <div className="text-xs text-gray-500 space-x-3 mt-1">
                          {v.rc_document_url && <PrivateDocLink docRef={v.rc_document_url} className="underline text-emerald-700">RC Doc</PrivateDocLink>}
                          {v.insurance_document_url && <PrivateDocLink docRef={v.insurance_document_url} className="underline text-emerald-700">Insurance Doc</PrivateDocLink>}
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        {statusBadge(v.verification_status)}
                        <button onClick={() => handleVehicleDecision(v.id, 'approve')} className="px-2 py-1 text-xs bg-emerald-600 text-white rounded">Approve</button>
                        <button onClick={() => handleVehicleDecision(v.id, 'reject')} className="px-2 py-1 text-xs bg-red-600 text-white rounded">Reject</button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Company Drivers */}
            {selectedApp.company_drivers && selectedApp.company_drivers.length > 0 && (
              <div>
                <h3 className="font-bold text-sm text-[#1B4332] mb-2">Company Drivers</h3>
                <div className="space-y-2">
                  {selectedApp.company_drivers.map((d: any) => (
                    <div key={d.id} className="flex flex-wrap items-center justify-between gap-2 p-3 border rounded-xl text-sm">
                      <div>
                        <strong>{d.full_name}</strong> · {d.mobile} · DL: <span className="font-mono">{d.driving_licence_number}</span>
                        {d.assigned_vehicle_reg && <span className="ml-2 text-xs bg-gray-100 px-2 py-0.5 rounded">Assigned: {d.assigned_vehicle_reg}</span>}
                      </div>
                      <div className="flex items-center gap-2">
                        {statusBadge(d.verification_status)}
                        <button onClick={() => handleCompanyDriverDecision(d.id, 'approve')} className="px-2 py-1 text-xs bg-emerald-600 text-white rounded">Approve</button>
                        <button onClick={() => handleCompanyDriverDecision(d.id, 'reject')} className="px-2 py-1 text-xs bg-red-600 text-white rounded">Reject</button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Partner Decision Controls */}
            <div className="border-t pt-4 space-y-3">
              <textarea
                value={actionNotes}
                onChange={(e) => setActionNotes(e.target.value)}
                rows={2}
                placeholder="Admin notes or reason (required for Reject / Request Docs / Suspend)..."
                className="w-full p-2.5 border rounded-xl text-sm"
              />
              <div className="flex flex-wrap gap-2">
                <button onClick={() => handleAppDecision(selectedApp.application_id, 'approve')} className="px-4 py-2 rounded-lg bg-emerald-700 text-white text-sm font-semibold inline-flex items-center gap-1">
                  <CheckCircle2 size={15} /> Approve Partner
                </button>
                <button onClick={() => handleAppDecision(selectedApp.application_id, 'request-docs')} className="px-4 py-2 rounded-lg bg-amber-600 text-white text-sm font-semibold inline-flex items-center gap-1">
                  <Clock size={15} /> Request Documents
                </button>
                <button onClick={() => handleAppDecision(selectedApp.application_id, 'reject')} className="px-4 py-2 rounded-lg bg-red-600 text-white text-sm font-semibold inline-flex items-center gap-1">
                  <XCircle size={15} /> Reject
                </button>
                <button onClick={() => handleAppDecision(selectedApp.application_id, 'suspend')} className="px-4 py-2 rounded-lg bg-gray-700 text-white text-sm font-semibold inline-flex items-center gap-1">
                  <ShieldAlert size={15} /> Suspend
                </button>
              </div>
            </div>

            {/* Audit Trail */}
            {selectedApp.audit_logs && selectedApp.audit_logs.length > 0 && (
              <div className="border-t pt-4">
                <h3 className="font-bold text-sm text-[#1B4332] mb-2 flex items-center gap-1">
                  <FileText size={14} /> Audit Trail
                </h3>
                <div className="space-y-1.5 text-xs text-gray-600">
                  {selectedApp.audit_logs.map((log: any) => (
                    <div key={log.id} className="flex justify-between bg-gray-50 px-3 py-2 rounded-lg">
                      <span>
                        <strong>{log.action}</strong> ({log.target_type}) : {log.from_status || 'new'} → <strong>{log.to_status}</strong>
                        {log.reason ? ` — ${log.reason}` : ''}
                      </span>
                      <span className="text-gray-400">{log.created_at ? new Date(log.created_at).toLocaleString() : ''}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
