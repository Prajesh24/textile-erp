import factory

from apps.masters import models as m


def unit(code: str) -> m.Unit:
    return m.Unit.objects.get(code=code)  # seeded by migration masters.0002


class WarehouseFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = m.Warehouse

    code = factory.Sequence(lambda n: f"WH{n}")
    name = factory.Sequence(lambda n: f"Warehouse {n}")


class RawMaterialFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = m.RawMaterial

    code = factory.Sequence(lambda n: f"YRN{n}")
    name = factory.Sequence(lambda n: f"Yarn {n}")
    type = "yarn"
    unit = factory.LazyFunction(lambda: unit("kg"))


class FabricQualityFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = m.FabricQuality

    code = factory.Sequence(lambda n: f"Q{n}")
    name = factory.Sequence(lambda n: f"Quality {n}")


class ColorFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = m.Color

    code = factory.Sequence(lambda n: f"C{n}")
    name = factory.Sequence(lambda n: f"Color {n}")


class FabricVariantFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = m.FabricVariant

    quality = factory.SubFactory(FabricQualityFactory)
    color = factory.SubFactory(ColorFactory)


class LoomFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = m.Loom

    code = factory.Sequence(lambda n: f"Loom-{n:02d}")


class CustomerFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = m.Customer

    name = factory.Sequence(lambda n: f"Customer {n}")
    pan_vat_no = factory.Sequence(lambda n: f"30{n:07d}")
    credit_limit = 100000
    credit_days = 30


class SupplierFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = m.Supplier

    name = factory.Sequence(lambda n: f"Supplier {n}")
    pan_vat_no = factory.Sequence(lambda n: f"60{n:07d}")
    credit_days = 30
