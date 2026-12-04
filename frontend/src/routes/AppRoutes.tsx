import { Navigate, Route, Routes } from "react-router-dom";
import AppLayout from "../components/layout/AppLayout";
import RequireAuth from "../components/layout/RequireAuth";
import AuthCallbackPage from "../pages/Auth/pages/AuthCallbackPage";
import LoginPage from "../pages/Auth/pages/LoginPage";
import RegisterPage from "../pages/Auth/pages/RegisterPage";
import DashboardPage from "../pages/Dashboard/pages/DashboardPage";
import NotFoundPage from "../pages/NotFound/pages/NotFoundPage";
import ProfilePage from "../pages/Profile/pages/ProfilePage";
import NewProjectPage from "../pages/Projects/pages/NewProjectPage";
import SettingsPage from "../pages/Settings/pages/SettingsPage";
import WorkbenchPage from "../pages/Workbench/pages/WorkbenchPage";
import { routePaths } from "./routePaths";

export default function AppRoutes() {
  return (
    <Routes>
      <Route path={routePaths.login} element={<LoginPage />} />
      <Route path={routePaths.register} element={<RegisterPage />} />
      <Route path={routePaths.authCallback} element={<AuthCallbackPage />} />
      <Route element={<RequireAuth />}>
        <Route element={<AppLayout />}>
          <Route path={routePaths.dashboard} element={<DashboardPage />} />
          <Route path={routePaths.newProject} element={<NewProjectPage />} />
          <Route path={routePaths.workbench} element={<WorkbenchPage />} />
          <Route path={routePaths.settings} element={<SettingsPage />} />
          <Route path={routePaths.profile} element={<ProfilePage />} />
          <Route path="/migrations/*" element={<Navigate to={routePaths.dashboard} replace />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Route>
    </Routes>
  );
}
