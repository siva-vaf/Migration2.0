import { Link } from "react-router-dom";
import { routePaths } from "../../../routes/routePaths";

export default function NotFoundPage() {
  return (
    <div className="page page-narrow not-found">
      <h1>Page not found</h1>
      <p className="muted">This address does not exist.</p>
      <Link to={routePaths.dashboard}>Back to your projects</Link>
    </div>
  );
}
