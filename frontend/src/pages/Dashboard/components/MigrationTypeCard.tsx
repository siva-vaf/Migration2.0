import Icon, { type IconName } from "../../../components/ui/Icon";
import TechIcon, { type TechName } from "../../../components/ui/TechIcon";

interface Props {
  icon: IconName;
  title: string;
  description: string;
  from: { tech: TechName; label: string };
  to: { tech: TechName; label: string };
  onSelect: () => void;
}

export default function MigrationTypeCard({ icon, title, description, from, to, onSelect }: Props) {
  return (
    <button type="button" className="mt-card" onClick={onSelect}>
      <span className="mt-card-icon">
        <Icon name={icon} size={18} />
      </span>
      <span className="mt-card-title">{title}</span>
      <span className="mt-card-desc">{description}</span>
      <span className="mt-card-example">
        <span className="stack-item">
          <span className="stack-logo">
            <TechIcon name={from.tech} size={13} />
          </span>
          <span className="stack-text">{from.label}</span>
        </span>
        <Icon name="arrowRight" size={13} className="stack-arrow" />
        <span className="stack-item">
          <span className="stack-logo">
            <TechIcon name={to.tech} size={13} />
          </span>
          <span className="stack-text">{to.label}</span>
        </span>
      </span>
      <span className="mt-card-cta">
        Create project <Icon name="arrowRight" size={13} />
      </span>
    </button>
  );
}
