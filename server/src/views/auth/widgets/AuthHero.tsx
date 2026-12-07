import { t, type Locale } from "../../../i18n";
import { BrandIcon } from "../../components/Brand";

export function AuthHero(props: { locale: Locale }) {
  return (
    <div class="auth-hero">
      <div>
        <p class="hero-kicker">{t(props.locale, "hero.kicker")}</p>
        <h2 class="hero-title">
          {t(props.locale, "hero.line1")}
          <br />
          {t(props.locale, "hero.line2")}
          <br />
          {t(props.locale, "hero.line3")}
        </h2>
        <p class="hero-copy">{t(props.locale, "hero.description")}</p>
      </div>
      <div class="hero-badge">
        <BrandIcon class="hero-mark" />
        <span>{t(props.locale, "hero.sync")}</span>
      </div>
    </div>
  );
}
