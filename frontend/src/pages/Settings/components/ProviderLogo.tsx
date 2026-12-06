import Icon from "../../../components/ui/Icon";
import TechIcon from "../../../components/ui/TechIcon";
import type { ProviderId } from "../types/settingsTypes";

/** Brand logo where Simple Icons has one (Gemini, Anthropic); a neutral icon otherwise. */
export default function ProviderLogo({ provider, size = 16 }: { provider: ProviderId; size?: number }) {
  if (provider === "gemini") return <TechIcon name="gemini" size={size} />;
  // Anthropic's mark is black: draw it in the text colour so it shows in dark mode too.
  if (provider === "anthropic") return <TechIcon name="anthropic" size={size} color="currentColor" />;
  if (provider === "openai_compatible") return <Icon name="monitor" size={size} />;
  return <Icon name="sparkles" size={size} />;
}
