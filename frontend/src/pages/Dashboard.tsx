import { Link } from "react-router";
import { useAuth } from "../auth";
import { Icon } from "../icons";

export default function Dashboard() {
  const { user } = useAuth();
  const firstName = user?.full_name.split(/\s+/)[0] ?? "";
  return (
    <>
      <header className="page-head">
        <div>
          <h1>Здравствуйте, {firstName}</h1>
          <p className="muted">Рабочий стол менеджера</p>
        </div>
      </header>
      <Link to="/catalog" className="search-link">
        <Icon name="search" />
        <span>Поиск по модели, например CM107-S</span>
      </Link>
      <section className="card pad">
        <h2>Что уже работает</h2>
        <ul className="plain-list">
          <li>Вход сотрудников по почте и паролю.</li>
          <li>
            <Link to="/catalog">Каталог и цены</Link>: поиск по модели среди прайсов всех поставщиков, цены в
            рублях по курсу поставщика, аналоги.
          </li>
        </ul>
        <p className="muted small">
          Задачи, последние сделки и заявки в сервис появятся здесь, когда будут готовы эти разделы.
        </p>
      </section>
    </>
  );
}
