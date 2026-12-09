import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "./auth/AuthContext";
import Layout from "./components/Layout";
import RequireAuth from "./components/RequireAuth";
import { ToastProvider } from "./lib/toast";
import Account from "./pages/Account";
import AgentDetail from "./pages/AgentDetail";
import Admin from "./pages/Admin";
import Settings from "./pages/Settings";
import Analytics from "./pages/Analytics";
import ConversationDetail from "./pages/ConversationDetail";
import Conversations from "./pages/Conversations";
import Leads from "./pages/Leads";
import AgentCall from "./pages/AgentCall";
import AgentEmbed from "./pages/AgentEmbed";
import AgentPlayground from "./pages/AgentPlayground";
import AgentNew from "./pages/AgentNew";
import Agents from "./pages/Agents";
import Knowledge from "./pages/Knowledge";
import KnowledgeDetail from "./pages/KnowledgeDetail";
import WebsiteForm from "./pages/WebsiteForm";
import Websites from "./pages/Websites";
import ForgotPassword from "./pages/ForgotPassword";
import Login from "./pages/Login";
import Overview from "./pages/Overview";
import Register from "./pages/Register";
import ResetPassword from "./pages/ResetPassword";
import VerifyEmail from "./pages/VerifyEmail";

export function AppRoutes() {
  return (
    <ToastProvider>
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/forgot-password" element={<ForgotPassword />} />
      <Route path="/reset-password" element={<ResetPassword />} />
      <Route path="/verify-email" element={<VerifyEmail />} />
      <Route element={<RequireAuth />}>
        <Route element={<Layout />}>
          <Route index element={<Overview />} />
          <Route path="websites" element={<Websites />} />
          <Route path="websites/new" element={<WebsiteForm />} />
          <Route path="websites/:id" element={<WebsiteForm />} />
          <Route path="knowledge" element={<Knowledge />} />
          <Route path="knowledge/:id" element={<KnowledgeDetail />} />
          <Route path="agents" element={<Agents />} />
          <Route path="agents/new" element={<AgentNew />} />
          <Route path="agents/:id" element={<AgentDetail />} />
          <Route path="agents/:id/playground" element={<AgentPlayground />} />
          <Route path="agents/:id/call" element={<AgentCall />} />
          <Route path="agents/:id/embed" element={<AgentEmbed />} />
          <Route path="conversations" element={<Conversations />} />
          <Route path="conversations/:id" element={<ConversationDetail />} />
          <Route path="leads" element={<Leads />} />
          <Route path="analytics" element={<Analytics />} />
          <Route path="settings" element={<Settings />} />
          <Route path="platform/*" element={<Admin />} />
          <Route path="account" element={<Account />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </ToastProvider>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </BrowserRouter>
  );
}
