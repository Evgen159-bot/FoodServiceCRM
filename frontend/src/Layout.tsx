import { NavLink, Outlet } from "react-router";
import { useAuth } from "./auth";
import { Icon, type IconName } from "./icons";

export const NAV: { to: string; icon: IconName; label: string }[] = [
  { to: "/", icon: "home", label: "Рабочий стол" },
  { to: "/catalog", icon: "search", label: "Каталог и цены" },
  { to: "/deals", icon: "deal", label: "Сделки и КП" },
  { to: "/clients", icon: "users", label: "Клиенты" },
  { to: "/prices", icon: "upload", label: "Прайсы поставщиков" },
  { to: "/service", icon: "wrench", label: "Сервис и ТО" },
];

function initials(name: string) {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join("");
}

export default function Layout() {
  const { user, logout } = useAuth();
  return (
    <div className="shell">
      <nav className="sidebar" aria-label="Разделы">
        <div className="brand">
          <div className="brand-mark">FS</div>
          <div className="brand-text">
            <span className="brand-name">FoodServiceCRM</span>
            <span className="muted small">Оборудование HoReCa</span>
          </div>
        </div>
        <div className="nav-list">
          {NAV.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.to === "/"} className="nav-item">
              <Icon name={item.icon} />
              <span>{item.label}</span>
            </NavLink>
          ))}
        </div>
        {user && (
          <div className="me">
            <div className="avatar">{initials(user.full_name)}</div>
            <div className="me-text">
              <span className="me-name">{user.full_name}</span>
              <span className="muted small">{user.role === "admin" ? "Администратор" : "Менеджер"}</span>
            </div>
            <button type="button" className="icon-btn" onClick={logout} aria-label="Выйти" title="Выйти">
              <Icon name="logout" />
            </button>
          </div>
        )}
      </nav>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
