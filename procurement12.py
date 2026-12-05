"""Three one-line 44-FZ notices, transcribed from public Kontur procurement cards.
Date = publication. Amount = initial ceiling, not award or shipment. Units as published.
"""
from decimal import Decimal

_ROWS = (
    ('Капивасертиб','2026-10-27','0164200001926003835','Тамбовская область',
     'таблетки 200 мг',1856,'шт','2150.30','3990956.80'),
    ('Семаглутид','2026-11-13','0105500000226001936','Республика Калмыкия',
     'раствор 1,34 мг/мл',2322,'мл','1614.39','3748613.58'),
    ('Олапариб','2026-11-16','0351300052626001022','Новосибирск',
     'таблетки 150 мг',560,'шт','2793.20','1564192.00'),
)

def _rub(v):
    return format(v,',.2f').replace(',',' ').replace('.',',')

def _case(name,date,reg,region,form,quantity,unit,price,amount):
    price=Decimal(price)
    amount=Decimal(amount)
    if not (price>0 and quantity>0 and price*quantity==amount):
        raise ValueError('Сумма извещения не совпадает с количеством и ценой')
    unit_note='шт. — таблетки' if unit=='шт' else 'мл — объём раствора'
    return dict(name=name,date=date,number=reg,region=region,form=form,kind='НМЦК',
        quantity=quantity,unit=unit,price=float(price),amount=float(amount),
        source='Контур.Закупки · извещение № '+reg,
        url='https://zakupki.kontur.ru/'+reg,
        eis_url='https://zakupki.gov.ru/epz/order/notice/ea20/view/common-info.html?regNumber='+reg,
        summary=(f'{region} · {form}. НМЦК по извещению № {reg} — '
                 f'{quantity:,} {unit} × {_rub(price)} ₽ = {_rub(amount)} ₽. '
                 f'Здесь {unit_note}. Сумма относится к одному объявленному лоту. '
                 'Фактическая оплата и объём поставки не проверены.').replace(f'{quantity:,}',f'{quantity:,}'.replace(',',' ')))

def cases():
    return [_case(*row) for row in _ROWS]
