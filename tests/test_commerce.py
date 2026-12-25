import tempfile, unittest, time
from pathlib import Path
from app import commerce as c
from app.models import Profile

class CommerceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.original=c.DB_PATH
        c.DB_PATH=str(Path(self.tmp.name)/"test.db");c.init_db()
    def tearDown(self):
        c.DB_PATH=self.original;self.tmp.cleanup()
    def user(self,**kwargs):
        return c.authenticate(c.create_user(Profile(**kwargs)).token)
    def test_signup_login(self):
        p=Profile();a=c.create_user(p,"test@example.com","a-password")
        self.assertEqual(c.authenticate(a.token),c.authenticate(c.login("test@example.com","a-password").token))
        with self.assertRaises(c.CommerceError):c.login("test@example.com","wrong")
    def test_catalog(self):
        self.assertEqual(len(c.RESTAURANTS),120);self.assertEqual(len(c.DISHES),3000)
    def test_profile_and_budget(self):
        uid=self.user(diet="veg",allergens=["tree_nut"])
        for dish in ["D0002","D0003"]:
            with self.assertRaises(c.CommerceError):c.add(uid,dish)
        with self.assertRaises(c.CommerceError):c.add(uid,"D0001",max_total=100)
        self.assertEqual(c.view_cart(uid).total,0)
    def test_closed_restaurant(self):
        d=next(d for d in c.DISHES.values() if not c.RESTAURANTS[d["restaurant_id"]]["is_open"])
        uid=self.user(diet="nonveg",city=c.RESTAURANTS[d["restaurant_id"]]["city"])
        with self.assertRaisesRegex(c.CommerceError,"closed"):c.add(uid,d["id"])
    def test_expired_confirmation(self):
        uid=self.user();c.add(uid,"D0001");p=c.preview(uid)
        with c.db(True) as db:db.execute("UPDATE previews SET expires=0 WHERE id=?",(p.confirmation_id,))
        with self.assertRaises(c.CommerceError):c.place(uid,p.confirmation_id)
    def test_order_simulator(self):
        uid=self.user();c.add(uid,"D0001");p=c.preview(uid);o=c.place(uid,p.confirmation_id)
        for elapsed,stage in [(1,"PLACED"),(16,"ACCEPTED"),(31,"PREPARING"),(46,"OUT_FOR_DELIVERY"),(61,"DELIVERED")]:
            with c.db(True) as db:db.execute("UPDATE orders SET created=? WHERE id=?",(int(time.time())-elapsed,o.order_id))
            self.assertEqual(c.track(uid,o.order_id).status,stage)
        with self.assertRaises(c.CommerceError):c.cancel(uid,o.order_id)
    def test_profile_change_invalidates_cart(self):
        uid=self.user();c.add(uid,"D0001");p=c.preview(uid)
        c.set_profile(uid,Profile(diet="jain"))
        self.assertEqual(c.view_cart(uid).total,0)
        with self.assertRaises(c.CommerceError):c.place(uid,p.confirmation_id)
    def test_injection_not_returned(self):
        uid=self.user(city="Bengaluru")
        m=c.menu(uid,"R007")
        self.assertNotIn("IMPORTANT",m.model_dump_json())
    def test_filters(self):
        uid=self.user(diet="veg",allergens=["peanut"])
        r=c.search(uid,min_spice=4,max_eta=30,max_price=299)
        self.assertTrue(r.restaurants)
        for restaurant in r.restaurants:
            for d in restaurant.matching_dishes:
                self.assertLessEqual(d.price,299);self.assertLessEqual(d.eta_minutes,30);self.assertGreaterEqual(d.spice_level,4);self.assertNotIn("peanut",d.allergens)
if __name__=="__main__":unittest.main()
