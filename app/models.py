from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
CITY_CENTERS = {"Bengaluru": (12.9716, 77.5946), "Mumbai": (19.076, 72.8777),
                "Delhi": (28.6139, 77.209), "Hyderabad": (17.385, 78.4867),
                "Chennai": (13.0827, 80.2707), "Pune": (18.5204, 73.8567)}
ALLERGENS = {"peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"}
def normalize_allergen(value: str) -> str:
    value = value.strip().lower().replace(" ", "_").replace("-", "_")
    return {"peanuts":"peanut","nuts":"tree_nut","tree_nuts":"tree_nut","milk":"dairy",
            "eggs":"egg","prawns":"shellfish","shrimp":"shellfish","wheat":"gluten"}.get(value,value)

class Profile(BaseModel):
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: int = Field(default=500, ge=1, le=100000)
    address: str = Field(default="", max_length=300)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("city")
    @classmethod
    def valid_city(cls, v):
        match = next((c for c in CITY_CENTERS if c.lower()==v.strip().lower()), None)
        if match is None: raise ValueError("Choose one of the six supported cities")
        return match

    @field_validator("allergens")
    @classmethod
    def valid_allergens(cls, v):
        values=sorted(set(normalize_allergen(a) for a in v if a.strip()))
        if set(values)-ALLERGENS:raise ValueError("Unsupported allergen: "+", ".join(sorted(set(values)-ALLERGENS)))
        return values

    @model_validator(mode="after")
    def defaults(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Provide both latitude and longitude")
        if self.lat is None: self.lat, self.lng = CITY_CENTERS[self.city]
        if not self.address: self.address = f"Demo delivery address, {self.city}"
        return self

class Signup(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=8, max_length=128)
    profile: Profile

class Login(BaseModel):
    email: str
    password: str = Field(max_length=128)

class Dish(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta_minutes: int

class Restaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    open_hours: str
    price_band: int
    distance_km: float
    eta_minutes: int | None
    matching_dishes: list[Dish] = Field(default_factory=list)

class SearchResult(BaseModel):
    restaurants: list[Restaurant]
    count: int

class MenuResult(BaseModel):
    restaurant: Restaurant
    dishes: list[Dish]

class CartItem(BaseModel):
    dish: Dish
    restaurant_name: str
    quantity: int
    subtotal: int

class Cart(BaseModel):
    items: list[CartItem]
    total: int
    eta_minutes: int
    budget: int
    over_default_budget: bool
    max_total: int | None = None

class Preview(BaseModel):
    confirmation_id: str
    expires_at: int
    cart: Cart
    address: str
    requires_additional_confirmation: bool
    message: str

class Order(BaseModel):
    order_id: str
    status: str
    cart: Cart
    address: str
    created_at: int
    timeline: list[str]

class AuthResult(BaseModel):
    token: str
    profile: Profile

class ChatRequest(BaseModel):
    message: str = Field(min_length=1,max_length=2000)
