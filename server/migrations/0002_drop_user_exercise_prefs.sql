-- The hidden-exercises table still has no reads or writes: the app does not use
-- it. Remove the dead schema from existing databases.
DROP TABLE IF EXISTS `user_exercise_prefs`;
