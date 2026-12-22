import React, { useState } from 'react';
import { AdminAuthProvider, useAdminAuth } from './context/AdminAuthContext';
import { AdminLogin } from './pages/AdminLogin';
import { AdminLayout } from './components/AdminLayout';
import { DashboardOverview } from './pages/DashboardOverview';
import { UserDirectory } from './pages/UserDirectory';
import { DataRequestsQueue } from './pages/DataRequestsQueue';
import { AuditLogs } from './pages/AuditLogs';
import { BroadcastManager } from './pages/BroadcastManager';
import { FarmerDataExport } from './pages/FarmerDataExport';
import { MartConsole } from './pages/MartConsole';
import { MartMarketplace } from './pages/MartMarketplace';
import { AgroGPTControlCentre } from './pages/AgroGPTControlCentre';
import { SystemMonitoring } from './pages/SystemMonitoring';
import { KnowledgeBaseManager } from './pages/KnowledgeBaseManager';
import { FeatureControlCentre } from './pages/FeatureControlCentre';
import { DepartmentsTeams } from './pages/DepartmentsTeams';
import { DataIntegrityCenter } from './pages/DataIntegrityCenter';
import { DatasetIntelligenceCenter } from './pages/DatasetIntelligenceCenter';
import { DroneOperations } from './pages/DroneOperations';
import { ContactSubmissionsCenter } from './pages/ContactSubmissionsCenter';
import { DiagnosisUsage } from './pages/DiagnosisUsage';
import { Subscriptions } from './pages/Subscriptions';
import { Governance } from './pages/Governance';
import LogisticsOperations from './pages/LogisticsOperations';
import ContentSchemes from './pages/ContentSchemes';
import { PlanManager } from './pages/PlanManager';
import { InputsCatalog } from './pages/InputsCatalog';
import { DriverApplications } from './pages/DriverApplications';
import { LogisticsDriverManagement } from './pages/LogisticsDriverManagement';
import { MandiManagement } from './pages/MandiManagement';
import { LogisticsMapsAdmin } from './pages/LogisticsMapsAdmin';

const AdminAppShell: React.FC = () => {
  const { user, profile, mfaRequired, loading } = useAdminAuth();
  const [currentTab, setCurrentTab] = useState<string>('overview');

  if (loading) {
    return (
      <div className="min-h-screen bg-[#FAF8F5] flex flex-col items-center justify-center space-y-4">
        <div className="w-10 h-10 border-4 border-[#2D6A4F] border-t-transparent rounded-full animate-spin"></div>
        <p className="text-sm font-medium text-[#1B4332]">Verifying administrator credentials...</p>
      </div>
    );
  }

  if (!user || !profile || mfaRequired) {
    return <AdminLogin />;
  }

  const renderTabContent = () => {
    switch (currentTab) {
      case 'overview':
        return <DashboardOverview />;
      case 'feature_control':
        return <FeatureControlCentre />;
      case 'departments':
        return <DepartmentsTeams />;
      case 'agrogpt':
        return <AgroGPTControlCentre />;
      case 'diagnosis_usage':
        return <DiagnosisUsage />;
      case 'governance':
        return <Governance />;
      case 'logistics_ops':
        return <LogisticsOperations />;
      case 'content_schemes':
        return <ContentSchemes />;
      case 'plans':
        return <PlanManager />;
      case 'subscriptions':
        return <Subscriptions />;
      case 'inputs_catalog':
        return <InputsCatalog />;
      case 'knowledge':
        return <KnowledgeBaseManager />;
      case 'datasets_intelligence':
        return <DatasetIntelligenceCenter />;
      case 'mandi_management':
        return <MandiManagement />;
      case 'logistics_maps':
        return <LogisticsMapsAdmin />;
      case 'drone_operations':
        return <DroneOperations />;
      case 'logistics_partners':
        return <LogisticsDriverManagement />;
      case 'driver_applications':
        return <DriverApplications />;
      case 'data_integrity':
        return <DataIntegrityCenter />;
      case 'system_health':
        return <SystemMonitoring />;
      case 'mart':
        return <MartConsole />;
      case 'mart_marketplace':
        return <MartMarketplace />;
      case 'broadcasts':
        return <BroadcastManager />;
      case 'farmer_exports':
        return <FarmerDataExport />;
      case 'users':
        return <UserDirectory />;
      case 'data_requests':
        return <DataRequestsQueue />;
      case 'contact_submissions':
        return <ContactSubmissionsCenter />;
      case 'audit_logs':
        return <AuditLogs />;
      default:
        return <DashboardOverview />;
    }
  };

  return (
    <AdminLayout currentTab={currentTab} onTabChange={setCurrentTab}>
      {renderTabContent()}
    </AdminLayout>
  );
};

export default function App() {
  return (
    <AdminAuthProvider>
      <AdminAppShell />
    </AdminAuthProvider>
  );
}
