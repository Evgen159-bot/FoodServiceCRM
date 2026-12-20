import { Navigate, Route, Routes, useLocation } from "react-router";
import type { ReactNode } from "react";
import { useAuth } from "./auth";
import Layout from "./Layout";
import Catalog from "./pages/Catalog";
import Dashboard from "./pages/Dashboard";
import Login from "./pages/Login";
import Placeholder from "./pages/Placeholder";

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="center muted">Загрузка…</div>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return children;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<RequireAuth><Layout /></RequireAuth>}>
        <Route index element={<Dashboard />} />
        <Route path="catalog" element={<Catalog />} />
        <Route path="deals" element={<Placeholder title="Сделки и КП" text="Позиции КП из каталога, счёт, статус оплаты из 1С." />} />
        <Route path="clients" element={<Placeholder title="Клиенты" text="Список заведений и карточка клиента с его оборудованием." />} />
        <Route path="prices" element={<Placeholder title="Прайсы поставщиков" text="Загрузка Excel-прайсов, курсы со сверкой с ЦБ, ручное подтверждение похожих названий." />} />
        <Route path="service" element={<Placeholder title="Сервис и ТО" text="Заявки на ремонт и плановое ТО, чат с клиентом через MAX." />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
