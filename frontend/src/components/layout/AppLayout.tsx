import { Outlet } from "react-router-dom";
import AppHeader from "./AppHeader";
import SidebarNavigation from "./SidebarNavigation";

export default function AppLayout() {
  return (
    <div className="app-layout">
      <SidebarNavigation />
      <div className="app-main">
        <AppHeader />
        <main className="app-content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
