import datetime as dt
import unittest
from query_scope_fix import scope,regions

class ScopeTests(unittest.TestCase):
    def parse(self,q):
        a,b,c=scope(q,dt.date(2026,12,4))
        return a.isoformat(),b.isoformat(),c
    def test_ru(self):
        for q in ('Найди исследования в РФ','Найди исследования в России','Найди исследования в России за месяц','Только РФ','Российские площадки','исследования в РФ и ЕС'):
            self.assertEqual(self.parse(q)[2],['RU','EU'] if 'ЕС' in q else ['RU'])
    def test_market(self):
        self.assertEqual(regions('Найди перспективные лекарственные молекулы и клеточные продукты, по которым появились новые клинические или регистрационные данные в США, Японии и Китае за последний месяц. Определи, какие из них стоит рассмотреть для разработки, лицензирования или производства в России.'),['US','JP','CN'])
        self.assertEqual(regions('Исследования в Китае и коммерческий потенциал в РФ'),['CN'])
        self.assertEqual(regions('Для рынка России найди исследования в Японии'),['JP'])
        self.assertEqual(regions('А только в РФ?'),['RU'])
        self.assertEqual(regions('Найди препараты для лечения диабета в Японии'),['JP'])
        self.assertEqual(regions('Для лицензирования в РФ'),[])
    def test_named_month(self):
        for q in ('за ноябрь 2025 года','в ноябре 2025','ноябрь 2025 г.'):
            self.assertEqual(self.parse(q)[:2],('2025-11-01','2025-11-30'))
        self.assertEqual(self.parse('в феврале 2024 года')[:2],('2024-02-01','2024-02-29'))
        self.assertEqual(self.parse('за декабрь 2026 года')[:2],('2026-12-01','2026-12-04'))
    def test_cutoff(self):
        self.assertEqual(self.parse('на 01.01.2025')[:2],('2024-12-03','2025-01-01'))
        self.assertEqual(self.parse('за 7 дней по состоянию на 2025-01-01')[:2],('2024-12-26','2025-01-01'))
        self.assertEqual(self.parse('с 01.01.2025')[:2],('2025-01-01','2026-12-04'))
    def test_preserved(self):
        self.assertEqual(self.parse('за прошлый месяц')[:2],('2026-11-01','2026-11-30'))
        self.assertEqual(self.parse('за последний месяц')[:2],('2026-11-05','2026-12-04'))
        self.assertEqual(self.parse('за 2025 год')[:2],('2025-01-01','2025-12-31'))
        self.assertEqual(self.parse('Клеточные продукты в Японии 01.05.2025–31.05.2025'),('2025-05-01','2025-05-31',['JP']))
    def test_invalid(self):
        for q in ('на 09.12.2026','за март 2027 года','01.02.2025–01.01.2025','на 30.02.2025'):
            with self.assertRaises(ValueError):self.parse(q)
