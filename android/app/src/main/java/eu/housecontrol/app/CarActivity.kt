package eu.housecontrol.app

/**
 * The same tiles on the screen of a car (Android Auto, Android 15 and newer). Android Auto lists it among the apps for a
 * parked car and closes it by itself when the car moves. It has a task of its own, so the app open on the phone stays there;
 * the login is shared. Presence, updates and permissions are done on the phone.
 */
class CarActivity : WebActivity()
