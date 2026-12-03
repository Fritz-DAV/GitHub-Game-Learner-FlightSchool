import math
import unittest

from flight_model import AIRCRAFT, AIRPORTS, Flight, clamp_look, next_time_scale


class FlightTests(unittest.TestCase):
    def test_every_aircraft_starts_on_each_departure_runway(self):
        for aircraft in AIRCRAFT:
            for airport in AIRPORTS:
                flight = Flight(aircraft, airport)
                self.assertTrue(airport.contains(flight.x, flight.y))
                self.assertEqual(flight.heading, airport.runway_heading)

    def test_secondary_runways_count_as_the_airport_runway(self):
        for airport in AIRPORTS:
            for runway in airport.extra_runways:
                self.assertTrue(airport.contains(*runway.position))
                self.assertIs(airport.runway_at(*runway.position), runway)

    def test_idle_aircraft_stays_on_ground(self):
        flight = Flight(wind_speed=0)
        for _ in range(120):
            flight.update(1 / 60)
        self.assertEqual(flight.z, 0)
        self.assertEqual(flight.ground_speed, 0)

    def test_throttle_accelerates_all_aircraft(self):
        for aircraft in AIRCRAFT:
            flight = Flight(aircraft, wind_speed=0)
            flight.throttle = 1
            for _ in range(600):
                flight.update(1 / 60)
            self.assertGreater(flight.ground_speed, 10)

    def test_brakes_slow_the_ground_roll(self):
        flight = Flight(wind_speed=0)
        flight.vx = 20
        flight.update(0.25, brake=True)
        self.assertLess(flight.ground_speed, 19.5)
        self.assertEqual(flight.z, 0)

    def test_wind_changes_airspeed_not_ground_speed(self):
        flight = Flight(wind_speed=10, wind_from=270, gusts=False)
        flight.vx = 30
        self.assertAlmostEqual(flight.airspeed, 20)
        self.assertAlmostEqual(flight.ground_speed, 30)

    def test_bank_produces_a_turn(self):
        flight = Flight(wind_speed=0)
        flight.z, flight.vx, flight.bank = 1000, 55, 20
        flight.on_ground = False
        old_heading = flight.heading
        flight.update(0.1)
        self.assertGreater(flight.heading, old_heading)
        self.assertLess(flight.vy, 0)

    def test_all_aircraft_can_take_off(self):
        for aircraft in AIRCRAFT:
            flight = Flight(aircraft, wind_speed=0)
            flight.throttle = 1
            for _ in range(3600):
                flight.update(1 / 60, elevator=0.4 if flight.airspeed > (
                    28 if aircraft == AIRCRAFT[0] else 65) and flight.pitch < 8 else 0)
                if flight.z > 10:
                    break
            self.assertGreater(flight.z, 10, aircraft.name)
            self.assertFalse(flight.crashed)
            self.assertTrue(flight.has_flown)

    def landing(self, destination=True):
        flight = Flight(wind_speed=0)
        airport = flight.destination if destination else flight.departure
        flight.x, flight.y = airport.position
        flight.heading = airport.runway_heading
        flight.z, flight.vz, flight.vx = 0.01, -1, 30
        flight.on_ground = False
        return flight

    def test_safe_destination_landing_completes_route(self):
        flight = self.landing()
        flight.update(0.02)
        self.assertTrue(flight.completed)
        self.assertFalse(flight.crashed)

    def test_other_airport_does_not_complete_route(self):
        flight = self.landing(destination=False)
        flight.update(0.02)
        self.assertFalse(flight.completed)
        self.assertFalse(flight.crashed)

    def test_destination_secondary_runways_accept_both_landing_directions(self):
        for airport in AIRPORTS:
            for runway in airport.extra_runways:
                for reverse in (0, 180):
                    with self.subTest(airport=airport.code, runway=runway.name, reverse=reverse):
                        flight = Flight(destination=airport, wind_speed=0)
                        flight.x, flight.y = runway.position
                        flight.heading = (runway.runway_heading + reverse) % 360
                        heading = math.radians(flight.heading)
                        flight.z, flight.vz = 0.01, -1
                        flight.vx, flight.vy = 30 * math.sin(heading), 30 * math.cos(heading)
                        flight.on_ground = False
                        flight.update(0.02)
                        self.assertTrue(flight.completed, flight.message)
                        self.assertFalse(flight.crashed)

    def test_hard_landings_cause_specific_damage_instead_of_ending_the_flight(self):
        for attribute, value, kinds in (
                ("vz", -4, ["tyres"]), ("vz", -6, ["gear", "tyres"]), ("bank", 30, ["wing"]),
                ("vx", 60, ["tyres"]), ("pitch", 20, ["tail"]), ("pitch", -8, ["nose_gear"]),
                ("heading", 90 + 20, ["tyres"]), ("x", 1e6, ["terrain"])):
            flight = self.landing()
            setattr(flight, attribute, value)
            flight.update(0.02)
            self.assertFalse(flight.crashed, (attribute, value))
            self.assertFalse(flight.completed)
            self.assertEqual(sorted(flight.damage_kinds), sorted(kinds), (attribute, value))
            self.assertIn("WARNING", flight.message)
            for text in flight.damage:
                self.assertIn(text, flight.message)

    def test_catastrophic_landings_crash_and_report_damage(self):
        for attribute, value in (("vz", -9), ("bank", 50), ("heading", 0)):
            flight = self.landing()
            setattr(flight, attribute, value)
            flight.update(0.02)
            self.assertTrue(flight.crashed, attribute)
            self.assertIn("CRASH", flight.message)
        flight = self.landing()
        flight.vz = -9
        flight.update(0.02)
        self.assertIn("Landing gear collapsed", flight.message)

    def test_damaged_aircraft_is_slowed_pulled_aside_and_cannot_fly_again(self):
        clean, broken = self.landing(), self.landing()
        broken.vz = -6
        for flight in (clean, broken):
            flight.update(0.02)
            for _ in range(240):
                flight.update(0.25 / 30)
        self.assertLess(broken.vx ** 2 + broken.vy ** 2, clean.vx ** 2 + clean.vy ** 2)
        broken.throttle = 1
        for _ in range(60 * 30):
            broken.update(1 / 30, elevator=1)
        self.assertEqual(broken.z, 0)
        self.assertTrue(broken.unflyable)

    def test_damaged_arrival_completes_only_once_stopped_at_destination(self):
        flight = self.landing()
        flight.vz = -4
        flight.update(0.02)
        self.assertFalse(flight.completed)
        airborne_at_touchdown = flight.summary()["airborne_time"]
        self.assertGreater(airborne_at_touchdown, 0)
        for _ in range(60 * 30):
            flight.update(1 / 30, brake=True)
        self.assertTrue(flight.completed)
        self.assertFalse(flight.disabled)
        self.assertAlmostEqual(flight.summary()["airborne_time"], airborne_at_touchdown)
        self.assertIn("Tyres burst", flight.message)

    def test_airborne_time_excludes_ground_roll_and_counts_multiple_flights(self):
        flight = Flight(wind_speed=0)
        for _ in range(4):
            flight.update(0.25)
        self.assertEqual(flight.summary()["airborne_time"], 0)
        flight.on_ground, flight.z, flight.vx = False, 1000, 30
        for _ in range(4):
            flight.update(0.25)
        airborne = flight.summary()["airborne_time"]
        self.assertAlmostEqual(airborne, 1)
        flight.on_ground, flight.z, flight.vx, flight.vy, flight.vz = True, 0, 0, 0, 0
        for _ in range(4):
            flight.update(0.25)
        self.assertAlmostEqual(flight.summary()["airborne_time"], airborne)
        flight.on_ground, flight.z, flight.vx = False, 1000, 30
        for _ in range(4):
            flight.update(0.25)
        self.assertAlmostEqual(flight.summary()["airborne_time"], 2)

    def test_disabled_off_runway_aircraft_is_reported_after_it_stops(self):
        flight = self.landing()
        flight.x = flight.y = 1e6
        flight.update(0.02)
        self.assertTrue(flight.unflyable)
        self.assertFalse(flight.disabled)
        for _ in range(1800):
            flight.update(1 / 30, brake=True)
            if flight.disabled:
                break
        self.assertTrue(flight.disabled)
        self.assertFalse(flight.crashed)
        self.assertFalse(flight.completed)
        self.assertIn("Aircraft disabled", flight.message)
        before = flight.time
        flight.update(0.1)
        self.assertGreater(flight.time, before)

    def test_unflyable_destination_arrival_completes_instead_of_being_disabled(self):
        flight = self.landing()
        flight.vz = -6
        flight.update(0.02)
        for _ in range(1800):
            flight.update(1 / 30, brake=True)
            if flight.completed:
                break
        self.assertTrue(flight.completed)
        self.assertFalse(flight.disabled)

    def test_tail_strike_on_over_rotation(self):
        flight = Flight(wind_speed=0)
        flight.vx = flight.vy = 20
        flight.pitch = 20
        flight.update(0.02)
        self.assertEqual(flight.damage_kinds, ["tail"])
        self.assertIn("tail strike", flight.message)

    def test_stall_reduces_lift(self):
        flight = Flight(wind_speed=0)
        flight.on_ground = False
        flight.z, flight.vx, flight.pitch = 1000, 30, 25
        flight.update(0.01)
        self.assertTrue(flight.stalled)
        self.assertLess(flight.vz, 0)

    def test_frame_substeps_are_consistent(self):
        one = Flight(wind_speed=0)
        many = Flight(wind_speed=0)
        one.throttle = many.throttle = 1
        one.update(0.1)
        for _ in range(12):
            many.update(1 / 120)
        self.assertAlmostEqual(one.x, many.x)
        self.assertAlmostEqual(one.vx, many.vx)

    def test_navigation_and_terminal_states(self):
        flight = Flight()
        distance, bearing = flight.navigation
        self.assertGreater(distance, 1000)
        self.assertTrue(0 <= bearing < 360)
        flight.crashed = True
        before = (flight.x, flight.y, flight.z)
        flight.update(0.2, elevator=1)
        self.assertEqual(before, (flight.x, flight.y, flight.z))

    def test_completed_and_crashed_flights_keep_their_final_summary(self):
        for outcome in ("completed", "crashed"):
            with self.subTest(outcome=outcome):
                flight = self.landing()
                if outcome == "crashed":
                    flight.vz = -9
                flight.update(0.02)
                self.assertTrue(getattr(flight, outcome))
                summary = flight.summary()
                flight.update(0.25, elevator=1, aileron=1, rudder=1, brake=True)
                self.assertEqual(flight.summary(), summary)
                self.assertEqual(summary["track"][-1], (flight.x, flight.y, flight.z, flight.time))

    def test_control_inertia_and_engine_spool_are_aircraft_dependent(self):
        responses = []
        for aircraft in AIRCRAFT:
            flight = Flight(aircraft, wind_speed=0)
            flight.on_ground = False
            flight.z, flight.vx, flight.throttle = 1000, 70, 1
            flight.update(0.1, elevator=1, aileron=1, rudder=1)
            self.assertTrue(0 < flight.pitch < 0.2)
            self.assertTrue(0 < flight.bank < 0.5)
            self.assertTrue(0 < flight.engine_power < 0.2)
            self.assertEqual((flight.elevator, flight.aileron, flight.rudder), (1, 1, 1))
            before, rate = flight.bank, flight.roll_rate
            flight.update(0.1)
            self.assertGreater(flight.bank, before)
            self.assertTrue(0 < flight.roll_rate < rate)
            self.assertEqual(flight.aileron, 0)
            responses.append((flight.pitch, flight.engine_power))
        self.assertGreater(responses[0][0], responses[1][0] * 2)
        self.assertGreater(responses[0][1], responses[1][1] * 3)

    def test_stationary_aircraft_cannot_rotate_and_engine_spools_down(self):
        flight = Flight(wind_speed=0)
        flight.update(0.25, elevator=1, aileron=1)
        self.assertEqual((flight.pitch, flight.bank), (0, 0))
        flight.engine_power = 1
        flight.update(0.1)
        self.assertTrue(0.8 < flight.engine_power < 1)

    def test_gear_is_fixed_or_ground_locked_and_jets_cycle_in_five_seconds(self):
        for aircraft in AIRCRAFT:
            flight = Flight(aircraft, wind_speed=0)
            flight.toggle_gear()
            self.assertTrue(flight.gear_down)
            flight.on_ground = False
            flight.z, flight.vx = 1000, 100 if flight.retractable_gear else 50
            flight.toggle_gear()
            if not flight.retractable_gear:
                flight.update(0.25)
                self.assertEqual(flight.gear, 1)
                continue
            for _ in range(10):
                flight.update(0.25)
            self.assertAlmostEqual(flight.gear, 0.5)
            for _ in range(10):
                flight.update(0.25)
            self.assertAlmostEqual(flight.gear, 0)
            flight.toggle_gear()
            for _ in range(20):
                flight.update(0.25)
            self.assertAlmostEqual(flight.gear, 1)
            self.assertFalse(flight.crashed)

    def test_extended_gear_adds_drag_and_gear_up_landings_fail(self):
        for aircraft in AIRCRAFT[1:]:
            extended, retracted = [Flight(aircraft, wind_speed=0) for _ in range(2)]
            for flight in (extended, retracted):
                flight.on_ground = False
                flight.z, flight.vx = 1000, 100
            retracted.gear, retracted.gear_down = 0, False
            extended.update(0.1)
            retracted.update(0.1)
            self.assertGreater(retracted.vx, extended.vx)
            for gear in (0, 0.5, 0.98, 1):
                flight = Flight(aircraft, wind_speed=0)
                flight.x, flight.y = flight.destination.position
                flight.heading = flight.destination.runway_heading
                flight.z, flight.vz, flight.vx = 0.01, -1, 65
                flight.on_ground = False
                flight.gear = gear
                flight.gear_down = gear == 1
                flight.update(0.02)
                self.assertEqual(flight.completed, gear == 1)
                self.assertFalse(flight.crashed)
                self.assertEqual(flight.damage_kinds, [] if gear == 1 else ["belly"])

    def test_concorde_takes_off_fast_and_reaches_supersonic_speed(self):
        flight = Flight(AIRCRAFT[3], wind_speed=0, gusts=False)
        flight.throttle = 1
        liftoff = None
        for step in range(30 * 400):
            # Rotate near 95 m/s, climb, then ease to a shallow cruise attitude.
            target = 12 if flight.z < 1500 else max(2, min(10, (15000 - flight.z) / 200))
            climb = 0.5 * max(-1, min(1, (target - flight.pitch) / 4)) if (
                flight.airspeed > 95) else 0
            if flight.z > 300 and flight.gear_down:
                flight.toggle_gear()
            flight.update(1 / 30, elevator=climb)
            if liftoff is None and not flight.on_ground:
                liftoff = flight.airspeed
        self.assertFalse(flight.crashed)
        self.assertEqual(flight.damage_kinds, [])
        self.assertGreater(liftoff, 90)
        self.assertLess(liftoff, 130)
        self.assertGreater(flight.mach, 1.1)


    def test_look_angles_wrap_yaw_and_limit_pitch(self):
        self.assertEqual(clamp_look(190, 0), (-170, 0))
        self.assertEqual(clamp_look(-190, 0), (170, 0))
        self.assertEqual(clamp_look(0, 120), (0, 80))
        self.assertEqual(clamp_look(0, -120), (0, -80))

    def test_fast_forward_cycles_through_2x_4x_8x_and_back(self):
        scale, seen = 1, []
        for _ in range(5):
            scale = next_time_scale(scale)
            seen.append(scale)
        self.assertEqual(seen, [2, 4, 8, 1, 2])


if __name__ == "__main__":
    unittest.main()
